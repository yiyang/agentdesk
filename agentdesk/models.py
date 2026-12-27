"""Protocol constants and roster helpers."""

from __future__ import annotations

from typing import Any

from .errors import ValidationError
from .guid import is_valid_guid

PROTOCOL_VERSION = 1
ROLES = ("worker", "master")
TASK_STATUSES = ("queued", "in_progress", "review", "done", "blocked", "cancelled")
ACTIVE_TASK_STATUSES = ("queued", "in_progress", "review", "blocked")
TERMINAL_TASK_STATUSES = ("done", "cancelled")


def empty_registry(workspace_id: str) -> dict[str, Any]:
    return {
        "schema": PROTOCOL_VERSION,
        "workspace_id": workspace_id,
        "master_guid": None,
        "agents": {},
    }


def validate_registry(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValidationError("agents.json 必须是 JSON 对象")
    data.setdefault("schema", PROTOCOL_VERSION)
    data.setdefault("workspace_id", "")
    data.setdefault("master_guid", None)
    data.setdefault("agents", {})
    if not isinstance(data["agents"], dict):
        raise ValidationError("agents.json.agents 必须是对象")
    return data


def normalize_registration(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValidationError("注册文件必须是 JSON 对象")
    guid = raw.get("guid")
    if not is_valid_guid(guid):
        raise ValidationError(f"注册文件里的 GUID 不合法：{guid!r}")
    open_id = raw.get("feishu_open_id")
    if not isinstance(open_id, str) or not open_id.strip():
        raise ValidationError("注册文件缺少 feishu_open_id")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("注册文件缺少 name")
    role = raw.get("role")
    if role not in ROLES:
        raise ValidationError(f"角色必须是 worker 或 master，当前为 {role!r}")
    capabilities = raw.get("capabilities", [])
    if not isinstance(capabilities, list) or not all(isinstance(item, str) for item in capabilities):
        raise ValidationError("capabilities 必须是字符串数组")
    return {
        "guid": guid,
        "feishu_open_id": open_id.strip(),
        "name": name.strip(),
        "role": role,
        "capabilities": capabilities,
        "cli_version": str(raw.get("cli_version", "")),
        "installed_at": str(raw.get("installed_at", "")),
    }


def active_agent(registry: dict[str, Any], guid: str) -> dict[str, Any] | None:
    entry = registry.get("agents", {}).get(guid)
    if isinstance(entry, dict) and entry.get("status") == "active":
        return entry
    return None


def permissions_for(guid: str, role: str) -> dict[str, Any]:
    read = [
        "INSTALL.md",
        "tasks/board",
        "tasks/*",
        "shared/*",
        "deliverables/*",
        "agents/*/outbox/*",
        "_control/agents.json",
        "join/*",
    ]
    write = [f"agents/{guid}/outbox/*", "join/*"]
    if role == "master":
        write.append("tasks/board (任务卡：只能新增，不改历史卡)")
    return {
        "read": read,
        "write": write,
        "cannot_write": ["_control/*", "shared/*", "deliverables/*", "INSTALL.md", "agents/<other>/outbox/*"],
    }