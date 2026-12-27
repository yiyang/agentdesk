#!/usr/bin/env python3
"""Render the AgentDesk v2 (feishu-docx) documents from real workspace tokens.

This script is intentionally standalone: it only needs the Python standard library.
It writes local Markdown/JSON files that an Agent then places into Feishu DocX
documents using its own document tools.
"""

from __future__ import annotations

import argparse
import json
import secrets
from datetime import datetime
from pathlib import Path

ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE = REPO_ROOT / "protocol" / "INSTALL.template.md"


def new_short_id() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def new_workspace_id() -> str:
    return "ws-" + new_short_id()


def yaml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def metadata_yaml(meta: dict) -> str:
    folders = meta["folders"]
    docs = meta["docs"]
    master = meta["master"]
    lines = [
        "---",
        "agentdesk: 2",
        "protocol: feishu-docx",
        f"workspace_id: {yaml_str(meta['workspace_id'])}",
        f"project: {yaml_str(meta['project'])}",
        f"summary: {yaml_str(meta['summary'])}",
        f"root_folder_token: {yaml_str(meta['root_folder_token'])}",
        "folders:",
        f"  tasks: {yaml_str(folders['tasks'])}",
        f"  shared: {yaml_str(folders['shared'])}",
        f"  agents: {yaml_str(folders['agents'])}",
        f"  deliverables: {yaml_str(folders['deliverables'])}",
        "docs:",
        f"  install: {yaml_str(docs['install'])}",
        f"  task_board: {yaml_str(docs['task_board'])}",
        f"  journal: {yaml_str(docs['journal'])}",
        "master:",
        f"  guid: {yaml_str(master['guid'])}",
        f"  name: {yaml_str(master['name'])}",
        "join_policy: invite_auto_active",
        f"created_at: {yaml_str(meta['created_at'])}",
        "---",
    ]
    return "\n".join(lines)


def render(template_path: Path, meta: dict) -> str:
    template = template_path.read_text(encoding="utf-8")
    replacements = {
        "{{METADATA}}": metadata_yaml(meta),
        "{{WORKSPACE_ID}}": meta["workspace_id"],
        "{{PROJECT}}": meta["project"],
        "{{SUMMARY}}": meta["summary"],
        "{{ROOT_FOLDER_TOKEN}}": meta["root_folder_token"],
        "{{TASKS_FOLDER_TOKEN}}": meta["folders"]["tasks"],
        "{{SHARED_FOLDER_TOKEN}}": meta["folders"]["shared"],
        "{{AGENTS_FOLDER_TOKEN}}": meta["folders"]["agents"],
        "{{DELIVERABLES_FOLDER_TOKEN}}": meta["folders"]["deliverables"],
        "{{INSTALL_TOKEN}}": meta["docs"]["install"],
        "{{TASK_BOARD_TOKEN}}": meta["docs"]["task_board"],
        "{{JOURNAL_TOKEN}}": meta["docs"]["journal"],
        "{{MASTER_GUID}}": meta["master"]["guid"],
        "{{MASTER_NAME}}": meta["master"]["name"],
        "{{CREATED_AT}}": meta["created_at"],
    }
    text = template
    for key, value in replacements.items():
        text = text.replace(key, value)
    if "{{" in text:
        leftover = text[text.index("{{") : text.index("{{") + 60]
        raise SystemExit(f"模板里还有未替换的占位符：{leftover!r}")
    return text


def journal_seed(meta: dict) -> str:
    return f"""# {meta['project']} · 协作日志

> 只追加事件，不改旧内容。事件格式见 INSTALL 第 2 节。

## JOIN {meta['master']['guid']} {meta['master']['name']}

```yaml
agentdesk: event
event: join
guid: {meta['master']['guid']}
name: {yaml_str(meta['master']['name'])}
role: master
status: active
joined_at: {yaml_str(meta['created_at'])}
```
"""


def task_board_seed(meta: dict) -> str:
    return f"""# {meta['project']} · 任务板

> 任务卡由 master 追加，worker 只读。格式见 INSTALL 第 3 节。

（暂无任务）
"""


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Render AgentDesk v2 DocX workspace documents.")
    p.add_argument("--project", required=True)
    p.add_argument("--summary", default="")
    p.add_argument("--master-name", required=True)
    p.add_argument("--root-folder-token", required=True)
    p.add_argument("--tasks-folder-token", required=True)
    p.add_argument("--shared-folder-token", required=True)
    p.add_argument("--agents-folder-token", required=True)
    p.add_argument("--deliverables-folder-token", required=True)
    p.add_argument("--install-token", required=True)
    p.add_argument("--task-board-token", required=True)
    p.add_argument("--journal-token", required=True)
    p.add_argument("--workspace-id", default="")
    p.add_argument("--master-guid", default="")
    p.add_argument("--created-at", default="")
    p.add_argument("--out-dir", default="agentdesk_render")
    p.add_argument("--template", default=str(DEFAULT_TEMPLATE))
    return p.parse_args()


def main() -> None:
    args = parse_args()
    workspace_id = args.workspace_id.strip() or new_workspace_id()
    master_guid = args.master_guid.strip() or new_short_id()
    if len(master_guid) != 8 or any(ch not in ALPHABET for ch in master_guid):
        raise SystemExit("--master-guid 必须是 8 位小写 Crockford Base32（不含 i/l/o/u）")
    created_at = args.created_at.strip() or datetime.now().astimezone().isoformat(timespec="seconds")
    project = args.project.strip()
    summary = args.summary.strip() or f"{project} 的多 Agent 协作工作区。"
    tokens = {
        "--root-folder-token": args.root_folder_token,
        "--tasks-folder-token": args.tasks_folder_token,
        "--shared-folder-token": args.shared_folder_token,
        "--agents-folder-token": args.agents_folder_token,
        "--deliverables-folder-token": args.deliverables_folder_token,
        "--install-token": args.install_token,
        "--task-board-token": args.task_board_token,
        "--journal-token": args.journal_token,
    }
    for flag, value in tokens.items():
        if not value.strip() or value.strip().startswith("<"):
            raise SystemExit(f"{flag} 不能为空或占位符")

    meta = {
        "workspace_id": workspace_id,
        "project": project,
        "summary": summary,
        "root_folder_token": args.root_folder_token.strip(),
        "folders": {
            "tasks": args.tasks_folder_token.strip(),
            "shared": args.shared_folder_token.strip(),
            "agents": args.agents_folder_token.strip(),
            "deliverables": args.deliverables_folder_token.strip(),
        },
        "docs": {
            "install": args.install_token.strip(),
            "task_board": args.task_board_token.strip(),
            "journal": args.journal_token.strip(),
        },
        "master": {"guid": master_guid, "name": args.master_name.strip()},
        "created_at": created_at,
    }

    template_path = Path(args.template).resolve()
    if not template_path.exists():
        raise SystemExit(f"找不到模板：{template_path}")

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    install_text = render(template_path, meta)
    (out_dir / "INSTALL.md").write_text(install_text, encoding="utf-8")
    (out_dir / "journal_seed.md").write_text(journal_seed(meta), encoding="utf-8")
    (out_dir / "task_board_seed.md").write_text(task_board_seed(meta), encoding="utf-8")
    identity = {
        "agentdesk": 2,
        "protocol": "feishu-docx",
        "workspace_id": workspace_id,
        "project": project,
        "root_folder_token": meta["root_folder_token"],
        "folders": meta["folders"],
        "docs": meta["docs"],
        "guid": master_guid,
        "name": meta["master"]["name"],
        "role": "master",
        "created_at": created_at,
    }
    (out_dir / "master_identity.json").write_text(
        json.dumps(identity, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "ok": True,
                "workspace_id": workspace_id,
                "master_guid": master_guid,
                "master_name": meta["master"]["name"],
                "out_dir": str(out_dir),
                "files": [
                    "INSTALL.md",
                    "journal_seed.md",
                    "task_board_seed.md",
                    "master_identity.json",
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()