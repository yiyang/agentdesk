import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentdesk.backends.local import LocalBackend
from agentdesk.errors import PermissionDenied
from agentdesk.templates import load_install_file

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_desk(args, home, open_id=None, expect=0):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["AGENTDESK_HOME"] = str(home)
    if open_id:
        env["AGENTDESK_LOCAL_OPEN_ID"] = open_id
    for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "AGENTDESK_INIT_APP_ID", "AGENTDESK_INIT_APP_SECRET"):
        env.pop(key, None)
    proc = subprocess.run(
        [sys.executable, "-m", "agentdesk", *args],
        cwd=str(REPO_ROOT),
        env=env,
        text=True,
        capture_output=True,
    )
    if expect is not None and proc.returncode != expect:
        raise AssertionError(
            f"desk {' '.join(args)} exited {proc.returncode}, expected {expect}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


class LocalWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "workspace"
        self.home_init = Path(self.tmp.name) / "home-init"
        self.home_worker = Path(self.tmp.name) / "home-worker"
        self.home_other = Path(self.tmp.name) / "home-other"
        run_desk(
            [
                "init", "--backend", "local", "--root", str(self.root),
                "--project", "测试项目", "--summary", "测试摘要",
                "--name", "boss", "--open-id", "ou_master_1",
            ],
            self.home_init,
        )
        self.install = str(self.root / "INSTALL.md")
        self.meta = load_install_file(Path(self.install))

    def tearDown(self):
        self.tmp.cleanup()

    def pending(self):
        proc = run_desk(["pending", "--install", self.install, "--json"], self.home_init)
        return json.loads(proc.stdout)["registrations"]

    def enroll(self, home, name, role, open_id):
        proc = run_desk(
            ["enroll", "--install", self.install, "--name", name, "--role", role, "--json"],
            home,
            open_id=open_id,
        )
        return json.loads(proc.stdout)["registration"]

    def approve(self, guid, role, expect=0):
        return run_desk(
            ["approve", guid, "--role", role, "--install", self.install],
            self.home_init,
            expect=expect,
        )

    def test_full_worker_master_workflow(self):
        self.assertEqual(self.meta["backend"], "local")
        self.assertTrue((self.root / "INSTALL.md").is_file())
        self.assertEqual(self.meta["workspace_id"].split("-")[0], "ws")

        # The initializer is already the active master — no separate enroll/approve.
        init_who = json.loads(run_desk(["whoami"], self.home_init).stdout)
        mguid = init_who["guid"]
        self.assertEqual(init_who["status"], "active")
        self.assertEqual(init_who["role"], "master")
        self.assertEqual(init_who["name"], "boss")
        self.assertIn("全部通过", run_desk(["doctor"], self.home_init).stdout)
        already = json.loads(
            run_desk(
                ["enroll", "--install", self.install, "--json"],
                self.home_init,
                open_id="ou_master_1",
            ).stdout
        )
        self.assertEqual(already["state"], "active")
        self.assertEqual(already["registration"]["guid"], mguid)

        # enroll worker, pending before approval, then approve
        worker = self.enroll(self.home_worker, "coder-1", "worker", "ou_worker_1")
        wguid = worker["guid"]
        self.assertRegex(wguid, r"^[0-9a-hjkmnp-tv-z]{8}$")
        rows = self.pending()
        self.assertEqual(rows[0]["state"], "pending")
        self.assertEqual(rows[0]["role"], "worker")

        pre = run_desk(["whoami"], self.home_worker)
        self.assertEqual(json.loads(pre.stdout)["status"], "pending")
        pre_doctor = run_desk(["doctor"], self.home_worker, expect=1)
        self.assertIn("pending", (pre_doctor.stderr + pre_doctor.stdout).lower())

        self.approve(wguid, "worker")
        who = json.loads(run_desk(["whoami"], self.home_worker).stdout)
        self.assertEqual(who["status"], "active")
        self.assertEqual(who["role"], "worker")
        self.assertEqual(who["guid"], wguid)
        doc = run_desk(["doctor"], self.home_worker)
        self.assertIn("全部通过", doc.stdout)

        # re-enroll reuses same GUID
        worker_again = self.enroll(self.home_worker, "coder-1", "worker", "ou_worker_1")
        self.assertEqual(worker_again["guid"], wguid)

        # A second master registration is still rejected while the initializer is master.
        other_master = self.enroll(self.home_other, "boss2", "master", "ou_master_2")
        rejected = self.approve(other_master["guid"], "master", expect=1)
        self.assertIn("最多一个 active master", rejected.stderr)

        # worker cannot create a task
        denied = run_desk(
            [
                "task", "create", "--assignee", wguid, "--title", "越权",
                "--output", "out/x.md", "--acceptance", "x",
            ],
            self.home_worker,
            expect=1,
        )
        self.assertIn("active master", denied.stderr)

        # owner shares input, master creates a task card
        brief = Path(self.tmp.name) / "brief.md"
        brief.write_text("原始简报内容\n", encoding="utf-8")
        run_desk(["put", str(brief), "shared/brief.md", "--install", self.install], self.home_init)
        created = run_desk(
            [
                "task", "create",
                "--assignee", wguid,
                "--title", "整理简报",
                "--input", "shared/brief.md",
                "--output", "out/result.md",
                "--acceptance", "内容与 brief 一致",
                "--acceptance", "包含来源",
                "--priority", "P1",
                "--body", "补充说明",
                "--json",
            ],
            self.home_init,
        )
        task_id = json.loads(created.stdout)["task"]["id"]
        self.assertTrue(task_id.startswith("T-"))
        self.assertEqual(json.loads(created.stdout)["task"]["created_by"], mguid)
        self.assertIn("补充说明", (self.root / "tasks" / "board.md").read_text(encoding="utf-8"))

        # both can lint; worker sees the task only in --mine
        run_desk(["lint-tasks"], self.home_worker)
        mine = json.loads(run_desk(["tasks", "--mine", "--json"], self.home_worker).stdout)["tasks"]
        self.assertEqual([t["id"] for t in mine], [task_id])
        master_tasks = json.loads(run_desk(["tasks", "--mine", "--json"], self.home_init).stdout)["tasks"]
        self.assertEqual(master_tasks, [])

        # pull -> output -> push v1
        pulled = json.loads(run_desk(["pull", task_id, "--json"], self.home_worker).stdout)
        task_dir = Path(pulled["task_dir"])
        self.assertEqual(
            (task_dir / "inputs" / "shared" / "brief.md").read_text(encoding="utf-8"),
            "原始简报内容\n",
        )
        self.assertTrue((task_dir / "out").is_dir())
        self.assertEqual(json.loads((task_dir / "task.json").read_text(encoding="utf-8"))["id"], task_id)

        # missing declared output should fail push
        missing = run_desk(["push", task_id], self.home_worker, expect=1)
        self.assertIn("缺少任务卡声明的输出文件", missing.stderr)

        (task_dir / "out" / "result.md").write_text("第一版结果\n", encoding="utf-8")
        pushed = json.loads(run_desk(["push", task_id, "--note", "第一版", "--json"], self.home_worker).stdout)
        self.assertEqual(pushed["attempt"], 1)
        manifest_path = self.root / "agents" / wguid / "outbox" / task_id / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["attempt"], 1)
        self.assertEqual(manifest["agent"]["guid"], wguid)
        self.assertEqual(len(manifest["files"]), 1)
        self.assertEqual(manifest["files"][0]["path"], "out/result.md")
        self.assertEqual(manifest["note"], "第一版")
        self.assertTrue((self.root / "agents" / wguid / "outbox" / task_id / "v1" / "out" / "result.md").is_file())

        # second push increments attempt and does not overwrite v1
        (task_dir / "out" / "result.md").write_text("第二版结果\n", encoding="utf-8")
        pushed2 = json.loads(run_desk(["push", task_id, "--json"], self.home_worker).stdout)
        self.assertEqual(pushed2["attempt"], 2)
        self.assertEqual(
            (self.root / "agents" / wguid / "outbox" / task_id / "v1" / "out" / "result.md").read_text(encoding="utf-8"),
            "第一版结果\n",
        )
        self.assertEqual(
            (self.root / "agents" / wguid / "outbox" / task_id / "v2" / "out" / "result.md").read_text(encoding="utf-8"),
            "第二版结果\n",
        )
        manifest2 = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest2["attempt"], 2)

        # statuses
        hello = json.loads(run_desk(["hello", "--json"], self.home_worker).stdout)
        self.assertTrue(hello["ok"])
        status = json.loads(
            (self.root / "agents" / wguid / "outbox" / "status.json").read_text(encoding="utf-8")
        )
        self.assertEqual(status["state"], "submitted")
        self.assertEqual(status["attempt"], 2)

        # worker cannot pull a task assigned to master (and malformed file lint fails)
        master_task = json.loads(
            run_desk(
                [
                    "task", "create", "--assignee", mguid, "--title", "master自己的任务",
                    "--output", "out/self.md", "--acceptance", "ok", "--json",
                ],
                self.home_init,
            ).stdout
        )["task"]["id"]
        wrong = run_desk(["pull", master_task], self.home_worker, expect=1)
        self.assertIn("不是你的任务", wrong.stderr)

        bad_file = Path(self.tmp.name) / "bad.md"
        bad_file.write_text("## T-20261227-bad\n\n没有代码块\n", encoding="utf-8")
        bad = run_desk(["lint-tasks", "--file", str(bad_file)], self.home_worker, expect=1)
        self.assertIn("FAIL", bad.stdout)

    def test_local_permission_matrix(self):
        worker = self.enroll(self.home_worker, "coder-1", "worker", "ou_worker_1")
        self.approve(worker["guid"], "worker")
        meta = self.meta
        entry = json.loads((self.root / "_control" / "agents.json").read_text(encoding="utf-8"))["agents"][worker["guid"]]
        backend = LocalBackend(meta, agent=entry)
        # allowed: read workspace, write own outbox, join
        self.assertIn("测试项目", backend.read_text("INSTALL.md"))
        self.assertIsInstance(backend.list_dir("shared"), list)
        backend.write_text(f"agents/{worker['guid']}/outbox/t.txt", "ok")
        # denied: shared, deliverables, control, other outbox, task board
        for path in (
            "shared/hack.txt",
            "deliverables/hack.txt",
            "_control/agents.json",
            "_control/workspace.json",
            "tasks/board",
            "agents/aaaaaaaa/outbox/hack.txt",
            "INSTALL.md",
        ):
            with self.subTest(path=path):
                with self.assertRaises(PermissionDenied):
                    backend.write_text(path, "no")
        with self.assertRaises(PermissionDenied):
            backend.append_task_card("## T-20261227-xxxx\n\n```yaml\nid: x\n```")

    def test_no_auto_master_keeps_empty_registry(self):
        root = Path(self.tmp.name) / "manual-workspace"
        home = Path(self.tmp.name) / "home-manual-init"
        home_master = Path(self.tmp.name) / "home-manual-master"
        run_desk(
            [
                "init", "--backend", "local", "--root", str(root), "--project", "手工模式",
                "--no-auto-master",
            ],
            home,
        )
        install = str(root / "INSTALL.md")
        registry = json.loads((root / "_control" / "agents.json").read_text(encoding="utf-8"))
        self.assertEqual(registry["agents"], {})
        self.assertFalse((home / "config.json").exists())
        master = json.loads(
            run_desk(
                ["enroll", "--install", install, "--name", "manual-master", "--role", "master", "--json"],
                home_master,
                open_id="ou_manual_master",
            ).stdout
        )["registration"]
        run_desk(["approve", master["guid"], "--role", "master", "--install", install], home)
        who = json.loads(run_desk(["whoami"], home_master).stdout)
        self.assertEqual(who["status"], "active")
        self.assertEqual(who["role"], "master")

    def test_embedded_cli_bundle_is_decodable_and_runnable(self):
        import base64
        import re
        import zipfile

        text = Path(self.install).read_text(encoding="utf-8")
        match = re.search(
            r"<!-- AGENTDESK_CLI_BASE64_BEGIN -->\s*```base64\n(.*?)\n```\s*<!-- AGENTDESK_CLI_BASE64_END -->",
            text,
            re.S,
        )
        self.assertIsNotNone(match)
        raw = base64.b64decode("".join(match.group(1).split()))
        zip_path = Path(self.tmp.name) / "desk.zip"
        zip_path.write_bytes(raw)
        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
        self.assertIn("__main__.py", names)
        self.assertIn("agentdesk/cli.py", names)
        self.assertIn("agentdesk/INSTALL.template.md", names)
        self.assertIn("yaml/__init__.py", names)
        self.assertNotIn("yaml/cyaml.py", names)
        proc = subprocess.run(
            [sys.executable, str(zip_path), "--version"], text=True, capture_output=True
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("0.1.2", proc.stdout)

    def test_nonempty_root_rejected(self):
        existing = Path(self.tmp.name) / "nonempty"
        existing.mkdir()
        (existing / "keep.txt").write_text("x", encoding="utf-8")
        proc = run_desk(
            ["init", "--backend", "local", "--root", str(existing), "--project", "X"],
            self.home_worker,
            expect=1,
        )
        self.assertIn("非空", proc.stderr)

    def test_duplicate_open_id_rejected(self):
        first = self.enroll(self.home_worker, "one", "worker", "ou_same")
        self.approve(first["guid"], "worker")
        second = self.enroll(self.home_other, "two", "worker", "ou_same")
        rejected = self.approve(second["guid"], "worker", expect=1)
        self.assertIn("已绑定", rejected.stderr)


if __name__ == "__main__":
    unittest.main()