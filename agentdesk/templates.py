"""Render and parse the self-describing INSTALL.md."""

from __future__ import annotations

import base64
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .errors import ValidationError
from .models import PROTOCOL_VERSION

FRONTMATTER_DELIMITER = "---"


def _read_template() -> str:
    try:
        return (
            resources.files("agentdesk")
            .joinpath("INSTALL.template.md")
            .read_text(encoding="utf-8")
        )
    except Exception:  # pragma: no cover - source checkout fallback
        fallback = Path(__file__).resolve().parent.parent / "template" / "INSTALL.md"
        return fallback.read_text(encoding="utf-8")


def workspace_frontmatter(workspace: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "agentdesk": PROTOCOL_VERSION,
        "workspace_id": workspace["workspace_id"],
        "project": workspace["project"],
        "summary": workspace.get("summary", "") or f"{workspace['project']} 的共享协作工作区。",
        "backend": workspace["backend"],
    }
    if workspace["backend"] == "local":
        meta["root"] = workspace["root"]
    else:
        meta["root_folder_token"] = workspace.get("root_folder_token", "")
        meta["task_doc_token"] = workspace.get("task_doc_token", "")
        meta["folders"] = dict(workspace.get("folders", {}))
    return meta


def cli_bundle_bytes() -> bytes:
    """Bytes of the embedded desk CLI zipapp (stdlib HTTP + pure-Python PyYAML)."""

    return resources.files("agentdesk").joinpath("desk_bundle.zip").read_bytes()


def cli_bundle_section() -> str:
    encoded = base64.b64encode(cli_bundle_bytes()).decode("ascii")
    lines = "\n".join(encoded[i : i + 100] for i in range(0, len(encoded), 100))
    return (
        "<!-- AGENTDESK_CLI_BASE64_BEGIN -->\n"
        "```base64\n"
        f"{lines}\n"
        "```\n"
        "<!-- AGENTDESK_CLI_BASE64_END -->"
    )


def render_install(workspace: dict[str, Any]) -> str:
    template = _read_template()
    meta = workspace_frontmatter(workspace)
    frontmatter = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
    body = template.replace("{{FRONTMATTER}}", frontmatter)
    body = body.replace("{{PROJECT}}", workspace["project"])
    body = body.replace("{{SUMMARY}}", meta["summary"])
    body = body.replace("{{WORKSPACE_ID}}", workspace["workspace_id"])
    body = body.replace("{{BACKEND}}", workspace["backend"])
    body = body.replace("{{CLI_BUNDLE}}", cli_bundle_section())
    return body


def parse_install_text(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != FRONTMATTER_DELIMITER:
        raise ValidationError("INSTALL.md 缺少 YAML 头（---）")
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == FRONTMATTER_DELIMITER:
            end = idx
            break
    if end is None:
        raise ValidationError("INSTALL.md 的 YAML 头没有闭合")
    try:
        meta = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise ValidationError(f"INSTALL.md YAML 头解析失败：{exc}") from exc
    if not isinstance(meta, dict):
        raise ValidationError("INSTALL.md YAML 头必须是映射")
    if meta.get("agentdesk") != PROTOCOL_VERSION:
        raise ValidationError(f"不支持的 agentdesk 版本：{meta.get('agentdesk')!r}")
    for key in ("workspace_id", "project", "backend"):
        if not meta.get(key):
            raise ValidationError(f"INSTALL.md 缺少 {key}")
    if meta["backend"] not in ("local", "feishu"):
        raise ValidationError(f"未知 backend：{meta['backend']}")
    if meta["backend"] == "local":
        if not meta.get("root"):
            raise ValidationError("local 工作区缺少 root")
    else:
        for key in ("root_folder_token", "task_doc_token"):
            if not meta.get(key):
                raise ValidationError(f"feishu 工作区缺少 {key}")
        folders = meta.get("folders")
        if not isinstance(folders, dict):
            raise ValidationError("feishu 工作区缺少 folders")
        for name in ("tasks", "shared", "agents", "deliverables", "join", "control"):
            if not folders.get(name):
                raise ValidationError(f"feishu 工作区缺少 folders.{name}")
    return meta


def load_install_file(path: Path) -> dict[str, Any]:
    return parse_install_text(path.read_text(encoding="utf-8"))