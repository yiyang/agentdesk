import json
import os
import unittest
from unittest import mock

from agentdesk.backends.feishu import FeishuBackend, FeishuClient, docx_blocks_to_markdown
from agentdesk.errors import NotFound, PermissionDenied, ValidationError
from agentdesk.guid import is_valid_guid
from agentdesk.tasks import parse_task_board, render_task_card
from agentdesk.templates import parse_install_text


class FakeFeishuClient:
    """In-memory stand-in for the subset of Feishu OpenAPI used by AgentDesk."""

    def __init__(self, app_id="init-app", app_secret="secret"):
        self.app_id = app_id
        self.app_secret = app_secret
        self._seq = 0
        self.folders = {"root": []}
        self.files = {}
        self.docs = {}

    def _id(self, prefix):
        self._seq += 1
        return f"{prefix}{self._seq:04d}"

    def create_folder(self, parent_token, name):
        token = self._id("fld")
        self.folders.setdefault(parent_token, []).append(
            {"name": name, "token": token, "type": "folder"}
        )
        self.folders[token] = []
        return token

    def list_files(self, folder_token):
        if folder_token not in self.folders:
            raise NotFound(f"no folder {folder_token}")
        return [dict(item) for item in self.folders[folder_token]]

    def upload_file(self, folder_token, name, data):
        token = self._id("file")
        self.files[token] = data
        self.folders.setdefault(folder_token, []).append(
            {"name": name, "token": token, "type": "file"}
        )
        return token

    def download_file(self, file_token):
        if file_token not in self.files:
            raise NotFound(f"no file {file_token}")
        return self.files[file_token]

    def delete_file(self, file_token):
        if file_token not in self.files:
            raise NotFound(f"no file {file_token}")
        del self.files[file_token]
        for entries in self.folders.values():
            entries[:] = [item for item in entries if item.get("token") != file_token]

    def create_doc(self, folder_token, title):
        token = self._id("doc")
        self.docs[token] = {
            "root": {"block_id": token, "block_type": 1, "children": []},
            "blocks": {},
        }
        self.folders.setdefault(folder_token, []).append(
            {"name": title, "token": token, "type": "docx"}
        )
        return token

    def append_blocks(self, document_id, blocks):
        doc = self.docs[document_id]
        for block in blocks:
            bid = self._id("blk")
            stored = dict(block)
            stored["block_id"] = bid
            doc["blocks"][bid] = stored
            doc["root"]["children"].append(bid)

    def get_blocks(self, document_id):
        doc = self.docs[document_id]
        return [doc["root"]] + [doc["blocks"][bid] for bid in doc["root"]["children"]]


def build_workspace(fake):
    root = "root"
    folders = {}
    for key, name in (
        ("tasks", "tasks"),
        ("shared", "shared"),
        ("agents", "agents"),
        ("deliverables", "deliverables"),
        ("join", "join"),
        ("control", "_control"),
    ):
        folders[key] = fake.create_folder(root, name)
    doc = fake.create_doc(folders["tasks"], "测试任务板")
    return {
        "agentdesk": 1,
        "workspace_id": "ws-test",
        "project": "测试项目",
        "summary": "测试",
        "backend": "feishu",
        "root_folder_token": root,
        "task_doc_token": doc,
        "folders": folders,
    }


class FeishuBackendTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeFeishuClient()
        self.ws = build_workspace(self.fake)
        self.admin = FeishuBackend(self.ws, self.fake, agent=None)

    def test_write_read_replace_and_nested(self):
        path = "join/7k3m9q2p.json"
        self.admin.write_text(path, "one")
        self.assertEqual(self.admin.read_text(path), "one")
        self.admin.write_text(path, "two")
        self.assertEqual(self.admin.read_text(path), "two")
        join_entries = self.fake.list_files(self.ws["folders"]["join"])
        self.assertEqual(len([e for e in join_entries if e["name"] == "7k3m9q2p.json"]), 1)

        self.admin.write_text("shared/a/b/input.txt", "nested")
        self.assertEqual(self.admin.read_text("shared/a/b/input.txt"), "nested")
        self.assertEqual(self.admin.list_dir("shared"), [{"name": "a", "type": "folder"}])

    def test_own_outbox_and_task_doc(self):
        outbox = self.admin.ensure_folder_path("agents", ["7k3m9q2p", "outbox"])
        agent = {"guid": "7k3m9q2p", "name": "w", "role": "worker", "outbox_token": outbox}
        backend = FeishuBackend(self.ws, self.fake, agent=agent)
        backend.write_text("agents/7k3m9q2p/outbox/status.json", '{"state":"idle"}')
        self.assertEqual(backend.read_text("agents/7k3m9q2p/outbox/status.json"), '{"state":"idle"}')

        # task board is a docx; admin can append, worker cannot
        task = {
            "id": "T-20261227-0001",
            "title": "测试",
            "assignee": "7k3m9q2p",
            "status": "queued",
            "priority": "P2",
            "depends_on": [],
            "inputs": [],
            "outputs": ["out/a.md"],
            "acceptance": ["ok"],
            "created_by": "owner",
            "revision": 1,
        }
        self.admin.append_task_card(render_task_card(task))
        board = backend.read_text("tasks/board")
        tasks, errors = parse_task_board(board)
        self.assertEqual(errors, [])
        self.assertEqual(tasks[0]["id"], "T-20261227-0001")
        with self.assertRaises(PermissionDenied):
            backend.append_task_card(render_task_card(task))

        # worker cannot write shared even though the fake has no ACL; the path layer
        # itself does not block it (Feishu ACL would), so use a real worker role check
        # only where the CLI implements it.
        master = {"guid": "aaaaaaaa", "name": "m", "role": "master", "outbox_token": None}
        master_backend = FeishuBackend(self.ws, self.fake, agent=master)
        master_backend.append_task_card(render_task_card({**task, "id": "T-20261227-0002"}))

    def test_missing_paths(self):
        with self.assertRaises(NotFound):
            self.admin.read_text("shared/nope.txt")
        with self.assertRaises(PermissionDenied):
            self.admin.write_text("_control/other.txt", "x")
        with self.assertRaises(PermissionDenied):
            self.admin.read_text("random/path.txt")


class FeishuInitTests(unittest.TestCase):
    def test_create_feishu_workspace(self):
        fake = FakeFeishuClient()
        fake.folders["root"] = []  # user-provided root folder token is "root"

        class FakeClass:
            @classmethod
            def from_init_env(cls):
                return fake

        with mock.patch("agentdesk.workspace.FeishuClient", FakeClass):
            from agentdesk.workspace import create_feishu_workspace

            workspace, install_token = create_feishu_workspace("root", "飞书测试", "一句话")

        self.assertRegex(workspace["workspace_id"], r"^ws-[0-9a-hjkm-tv-z]{8}$")
        self.assertTrue(is_valid_guid("aaaaaaaa"))
        self.assertEqual(set(workspace["folders"]), {"tasks", "shared", "agents", "deliverables", "join", "control"})
        install_text = fake.download_file(install_token).decode("utf-8")
        meta = parse_install_text(install_text)
        self.assertEqual(meta["workspace_id"], workspace["workspace_id"])
        self.assertEqual(meta["task_doc_token"], workspace["task_doc_token"])
        self.assertEqual(meta["folders"]["control"], workspace["folders"]["control"])

        admin = FeishuBackend(workspace, fake, agent=None)
        registry = json.loads(admin.read_text("_control/agents.json"))
        self.assertEqual(registry["agents"], {})
        self.assertEqual(registry["schema"], 1)
        board = admin.read_text("tasks/board")
        self.assertIn("飞书测试", board)
        self.assertIn("任务板", board)


class FeishuEnvTests(unittest.TestCase):
    def test_init_bot_env_separate_from_agent_env(self):
        old = {key: os.environ.get(key) for key in (
            "FEISHU_APP_ID", "FEISHU_APP_SECRET", "AGENTDESK_INIT_APP_ID", "AGENTDESK_INIT_APP_SECRET"
        )}
        try:
            for key in old:
                os.environ.pop(key, None)
            with self.assertRaises(ValidationError):
                FeishuClient.from_env()
            with self.assertRaises(ValidationError):
                FeishuClient.from_init_env()

            os.environ["FEISHU_APP_ID"] = "agent-app"
            os.environ["FEISHU_APP_SECRET"] = "agent-secret"
            agent = FeishuClient.from_env()
            self.assertEqual((agent.app_id, agent.app_secret), ("agent-app", "agent-secret"))
            # fallback when no dedicated init bot is configured
            fallback = FeishuClient.from_init_env()
            self.assertEqual((fallback.app_id, fallback.app_secret), ("agent-app", "agent-secret"))

            os.environ["AGENTDESK_INIT_APP_ID"] = "init-app"
            os.environ["AGENTDESK_INIT_APP_SECRET"] = "init-secret"
            init_client = FeishuClient.from_init_env()
            self.assertEqual((init_client.app_id, init_client.app_secret), ("init-app", "init-secret"))
            agent2 = FeishuClient.from_env()
            self.assertEqual(agent2.app_id, "agent-app")
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_permission_error_detection(self):
        client = FeishuClient("a", "b", session=object())
        self.assertTrue(client._is_permission_error(403, 0, "forbidden"))
        self.assertTrue(client._is_permission_error(400, 1063002, "permission denied"))
        self.assertTrue(client._is_permission_error(400, 999999, "无权限读取"))
        self.assertFalse(client._is_permission_error(400, 999999, "invalid request"))


class FakeResponse:
    def __init__(self, status_code=200, content=b"", content_type="application/json", payload=None):
        self.status_code = status_code
        self.content = content
        self.headers = {"content-type": content_type}
        self.text = content.decode("utf-8", "replace") if content else ""
        self._payload = payload

    def json(self):
        if self._payload is not None:
            return self._payload
        return json.loads(self.content.decode("utf-8"))


class FakeRawSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)


class FeishuRawDownloadTests(unittest.TestCase):
    def test_json_file_download_is_returned_intact(self):
        payload = b'{"guid": "7k3m9q2p", "role": "worker"}'
        session = FakeRawSession([
            FakeResponse(content=b'{"code":0,"tenant_access_token":"t-test","expire":7200}', content_type="application/json", payload={"code": 0, "tenant_access_token": "t-test", "expire": 7200}),
            FakeResponse(content=payload, content_type="application/json"),
        ])
        client = FeishuClient("a", "b", session=session)
        data = client.download_file("file-token")
        self.assertEqual(data, payload)

    def test_error_download_raises(self):
        session = FakeRawSession([
            FakeResponse(content=b'{"code":0,"tenant_access_token":"t-test","expire":7200}', payload={"code": 0, "tenant_access_token": "t-test", "expire": 7200}),
            FakeResponse(status_code=403, content=b'{"code":1770032,"msg":"forbidden"}', payload={"code": 1770032, "msg": "forbidden"}),
        ])
        client = FeishuClient("a", "b", session=session)
        with self.assertRaises(PermissionDenied):
            client.download_file("file-token")


if __name__ == "__main__":
    unittest.main()