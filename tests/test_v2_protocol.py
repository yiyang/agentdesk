import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "render_v2.py"
TEMPLATE = REPO_ROOT / "protocol" / "INSTALL.template.md"


class RenderV2Tests(unittest.TestCase):
    def _run(self, out_dir: Path, **overrides: str) -> subprocess.CompletedProcess:
        args = {
            "--project": "演示工作区",
            "--summary": "用一个共享飞书文件夹组织 Agent",
            "--master-name": "主控",
            "--root-folder-token": "fld_root_example",
            "--tasks-folder-token": "fld_tasks_example",
            "--shared-folder-token": "fld_shared_example",
            "--agents-folder-token": "fld_agents_example",
            "--deliverables-folder-token": "fld_deliv_example",
            "--install-token": "doc_install_example",
            "--task-board-token": "doc_board_example",
            "--journal-token": "doc_journal_example",
            "--workspace-id": "ws-demo1234",
            "--master-guid": "7k3m9q2p",
            "--created-at": "2026-01-01T09:00:00+08:00",
            "--out-dir": str(out_dir),
        }
        args.update(overrides)
        cmd = [sys.executable, str(SCRIPT)]
        for key, value in args.items():
            cmd.extend([key, value])
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_render_outputs_are_self_contained(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "render"
            proc = self._run(out)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["master_guid"], "7k3m9q2p")
            self.assertEqual(payload["workspace_id"], "ws-demo1234")

            install = (out / "INSTALL.md").read_text(encoding="utf-8")
            self.assertNotIn("{{", install)
            self.assertIn("agentdesk: 2", install)
            self.assertIn("protocol: feishu-docx", install)
            self.assertIn("fld_tasks_example", install)
            self.assertIn("doc_journal_example", install)
            self.assertIn("7k3m9q2p", install)
            self.assertIn("invite_auto_active", install)
            for section in ("1. 身份", "2. 协作日志", "3. 任务板", "4. Worker", "5. Master"):
                self.assertIn(section, install)

            journal = (out / "journal_seed.md").read_text(encoding="utf-8")
            self.assertIn("## JOIN 7k3m9q2p 主控", journal)
            self.assertIn("role: master", journal)
            self.assertIn("status: active", journal)

            board = (out / "task_board_seed.md").read_text(encoding="utf-8")
            self.assertIn("任务板", board)

            identity = json.loads((out / "master_identity.json").read_text(encoding="utf-8"))
            self.assertEqual(identity["guid"], "7k3m9q2p")
            self.assertEqual(identity["workspace_id"], "ws-demo1234")
            self.assertEqual(identity["role"], "master")
            self.assertEqual(identity["docs"]["journal"], "doc_journal_example")

    def test_invalid_master_guid_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run(Path(tmp) / "render", **{"--master-guid": "bad"})
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("master-guid", proc.stderr)

    def test_placeholder_token_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run(Path(tmp) / "render", **{"--install-token": "<INSTALL 文档 token>"})
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("install-token", proc.stderr)

    def test_template_has_expected_placeholders(self):
        text = TEMPLATE.read_text(encoding="utf-8")
        for placeholder in (
            "{{WORKSPACE_ID}}",
            "{{PROJECT}}",
            "{{SUMMARY}}",
            "{{ROOT_FOLDER_TOKEN}}",
            "{{MASTER_GUID}}",
            "{{MASTER_NAME}}",
            "{{INSTALL_TOKEN}}",
            "{{TASK_BOARD_TOKEN}}",
            "{{JOURNAL_TOKEN}}",
        ):
            self.assertIn(placeholder, text)
        self.assertIn("只追加", text)


if __name__ == "__main__":
    unittest.main()