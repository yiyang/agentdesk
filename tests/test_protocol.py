import tempfile
import unittest
from pathlib import Path

from agentdesk.errors import ValidationError
from agentdesk.guid import GUID_RE, generate_guid, is_valid_guid
from agentdesk.models import empty_registry, normalize_registration
from agentdesk.tasks import (
    card_to_docx_blocks,
    make_task_id,
    normalize_task,
    parse_task_board,
    render_task_card,
)
from agentdesk.templates import parse_install_text, render_install
from agentdesk.backends.feishu import docx_blocks_to_markdown


def sample_task(**overrides):
    task = {
        "id": "T-20261227-0001",
        "title": "整理简报",
        "assignee": "7k3m9q2p",
        "status": "queued",
        "priority": "P1",
        "depends_on": [],
        "inputs": ["shared/brief.md"],
        "outputs": ["out/result.md"],
        "acceptance": ["内容与 brief 一致"],
        "created_by": "owner",
        "revision": 1,
    }
    task.update(overrides)
    return task


class GuidTests(unittest.TestCase):
    def test_format(self):
        value = generate_guid()
        self.assertEqual(len(value), 8)
        self.assertRegex(value, GUID_RE)
        self.assertTrue(is_valid_guid(value))
        self.assertFalse(is_valid_guid("c-7k3m9q2p"))
        self.assertFalse(is_valid_guid("7K3M9Q2P"))
        self.assertFalse(is_valid_guid("1234567"))  # 7 chars
        self.assertFalse(is_valid_guid("7k3m9q2i"))  # i is excluded

    def test_collision_avoidance(self):
        existing = {generate_guid() for _ in range(20)}
        value = generate_guid(existing)
        self.assertNotIn(value, existing)


class TaskTests(unittest.TestCase):
    def test_roundtrip(self):
        task = normalize_task(sample_task())
        markdown = "# 任务板\n\n## 总览\n\nbody\n\n" + render_task_card(task, "请完成")
        tasks, errors = parse_task_board(markdown)
        self.assertEqual(errors, [])
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["id"], "T-20261227-0001")
        self.assertEqual(tasks[0]["assignee"], "7k3m9q2p")
        self.assertEqual(tasks[0]["_body"], "请完成")

    def test_rejects_bad_fields(self):
        cases = [
            {"assignee": "张三"},
            {"assignee": "c-7k3m9q2p"},
            {"status": "unknown"},
            {"outputs": ["shared/x.md"]},
            {"outputs": ["out/../secret.txt"]},
            {"inputs": ["../secret.txt"]},
            {"inputs": ["_control/agents.json"]},
            {"acceptance": []},
            {"depends_on": ["T-20261227-0001"]},
            {"created_by": ""},
            {"revision": 0},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(Exception):
                    normalize_task(sample_task(**overrides))

    def test_id_must_match_heading(self):
        card = render_task_card(sample_task())
        bad = card.replace("## T-20261227-0001", "## T-20261227-9999")
        tasks, errors = parse_task_board(bad)
        self.assertTrue(any("不一致" in error for error in errors))

    def test_duplicate_and_dependency_lint(self):
        first = render_task_card(sample_task())
        dup = render_task_card(sample_task(title="重复"))
        _, errors = parse_task_board(first + "\n" + dup)
        self.assertTrue(any("重复" in error for error in errors))

        missing_dep = render_task_card(sample_task(depends_on=["T-20261227-9999"]))
        _, errors = parse_task_board(missing_dep)
        self.assertTrue(any("depends_on" in error for error in errors))

    def test_make_task_id(self):
        task_id = make_task_id(set())
        self.assertTrue(task_id.startswith("T-"))
        self.assertNotEqual(task_id, make_task_id({task_id}))
        self.assertNotEqual(task_id, make_task_id({task_id}))

    def test_card_to_docx_blocks(self):
        card = render_task_card(sample_task(), "补充说明")
        blocks = card_to_docx_blocks(card)
        self.assertEqual([b["block_type"] for b in blocks], [4, 14, 2])
        self.assertIn("T-20261227-0001", blocks[0]["heading2"]["elements"][0]["text_run"]["content"])
        self.assertIn("assignee: 7k3m9q2p", blocks[1]["code"]["elements"][0]["text_run"]["content"])
        self.assertEqual(blocks[2]["text"]["elements"][0]["text_run"]["content"], "补充说明")

    def test_roster_validation(self):
        registry = empty_registry("ws-test")
        registry["agents"]["7k3m9q2p"] = {
            "guid": "7k3m9q2p",
            "feishu_open_id": "ou_x",
            "name": "a",
            "role": "worker",
            "status": "active",
        }
        tasks, errors = parse_task_board(render_task_card(sample_task()), registry)
        self.assertEqual(errors, [])
        self.assertEqual(len(tasks), 1)
        # unknown assignee fails when a roster is provided
        _, errors = parse_task_board(
            render_task_card(sample_task(assignee="aaaaaaaa")), registry
        )
        self.assertTrue(any("assignee" in error for error in errors))


class RegistrationTests(unittest.TestCase):
    def test_registration(self):
        reg = normalize_registration(
            {
                "guid": "7k3m9q2p",
                "feishu_open_id": "ou_123",
                "name": "worker-1",
                "role": "worker",
                "capabilities": ["python"],
                "cli_version": "0.1.0",
                "installed_at": "2026-12-27T00:00:00Z",
            }
        )
        self.assertEqual(reg["role"], "worker")
        with self.assertRaises(ValidationError):
            normalize_registration({"guid": "bad", "feishu_open_id": "ou", "name": "x", "role": "worker"})
        with self.assertRaises(ValidationError):
            normalize_registration({"guid": "7k3m9q2p", "feishu_open_id": "ou", "name": "x", "role": "boss"})


class TemplateTests(unittest.TestCase):
    def test_render_and_parse_local(self):
        ws = {
            "workspace_id": "ws-test",
            "project": "测试项目",
            "summary": "一句话说明",
            "backend": "local",
            "root": "/tmp/ad",
        }
        text = render_install(ws)
        self.assertTrue(text.startswith("---\n"))
        meta = parse_install_text(text)
        self.assertEqual(meta["workspace_id"], "ws-test")
        self.assertEqual(meta["backend"], "local")
        self.assertNotIn("{{", text)
        self.assertIn("AGENTDESK_INIT_APP_ID", text)

    def test_render_and_parse_feishu(self):
        ws = {
            "workspace_id": "ws-test",
            "project": "飞书项目",
            "summary": "飞书测试",
            "backend": "feishu",
            "root_folder_token": "fld_root",
            "task_doc_token": "dox_doc",
            "folders": {
                "tasks": "fld_tasks",
                "shared": "fld_shared",
                "agents": "fld_agents",
                "deliverables": "fld_deliv",
                "join": "fld_join",
                "control": "fld_ctrl",
            },
        }
        text = render_install(ws)
        meta = parse_install_text(text)
        self.assertEqual(meta["folders"]["join"], "fld_join")
        self.assertEqual(meta["task_doc_token"], "dox_doc")

    def test_bad_install(self):
        with self.assertRaises(ValidationError):
            parse_install_text("# no frontmatter")
        with self.assertRaises(ValidationError):
            parse_install_text("---\nagentdesk: 2\n---\n")


class FeishuDocxTests(unittest.TestCase):
    def test_blocks_to_markdown(self):
        items = [
            {
                "block_id": "root",
                "block_type": 1,
                "children": ["h", "code", "t"],
            },
            {
                "block_id": "h",
                "block_type": 4,
                "heading2": {"elements": [{"text_run": {"content": "T-20261227-0001 测试"}}]},
            },
            {
                "block_id": "code",
                "block_type": 14,
                "code": {"elements": [{"text_run": {"content": "id: T-20261227-0001\ntitle: 测试\nassignee: 7k3m9q2p\nstatus: queued\noutputs: [out/x.md]\nacceptance: [ok]\ncreated_by: owner\n"}}]},
            },
            {
                "block_id": "t",
                "block_type": 2,
                "text": {"elements": [{"text_run": {"content": "正文说明"}}]},
            },
        ]
        md = docx_blocks_to_markdown(items)
        self.assertIn("## T-20261227-0001 测试", md)
        self.assertIn("```\nid: T-20261227-0001", md)
        self.assertIn("正文说明", md)
        cards, errors = parse_task_board(md)
        self.assertEqual(errors, [])
        self.assertEqual(cards[0]["id"], "T-20261227-0001")


if __name__ == "__main__":
    unittest.main()