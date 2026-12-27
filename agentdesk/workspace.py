"""High-level AgentDesk workspace operations.

This module contains the protocol logic: creating workspaces, enrolling and approving
agents, task pull/push, doctor probes and formatting helpers. Storage details live
in ``agentdesk.backends``.
"""

from __future__ import annotations

import getpass
import json
import os
import secrets
from pathlib import Path
from typing import Any

from .backends.feishu import FeishuBackend, FeishuClient
from .backends.local import LocalBackend
from .config import (
    load_config,
    load_identity,
    new_identity,
    save_config,
    save_identity,
    workdir_path,
)
from .errors import (
    Conflict,
    DeskError,
    NotFound,
    PermissionDenied,
    ValidationError,
)
from .guid import ALPHABET, generate_guid, is_valid_guid
from .models import (
    ACTIVE_TASK_STATUSES,
    PROTOCOL_VERSION,
    ROLES,
    active_agent,
    empty_registry,
    normalize_registration,
    permissions_for,
    validate_registry,
)
from .tasks import (
    TASK_ID_RE,
    make_task_id,
    normalize_task,
    parse_task_board,
    render_task_card,
    validate_task_against_roster,
)
from .templates import load_install_file, parse_install_text, render_install
from .util import now_iso, safe_relpath, sha256_bytes

VERSION = "0.1.1"
FOLDER_KEYS = ("tasks", "shared", "agents", "deliverables", "join", "control")
FOLDER_NAMES = {
    "tasks": "tasks",
    "shared": "shared",
    "agents": "agents",
    "deliverables": "deliverables",
    "join": "join",
    "control": "_control",
}


def _new_workspace_id() -> str:
    return "ws-" + "".join(secrets.choice(ALPHABET) for _ in range(8))


def _board_header(project: str) -> str:
    return (
        f"# {project} · 任务板\n\n"
        "> 每条任务一个 `## T-... 标题` 小节，下面放一个 YAML 代码块。\n"
        "> 任务卡只能由 owner 或 active master 新增/维护；worker 只读。\n"
        "> 用 `desk lint-tasks` 校验格式，用 `desk tasks --mine` 查看自己的任务。\n\n"
        "## 任务总览\n\n"
        "| 任务号 | 标题 | 指派给 | 状态 | 依赖 |\n"
        "| --- | --- | --- | --- | --- |\n"
    )


def _shared_readme(project: str) -> str:
    return (
        f"# {project} · shared\n\n"
        "这里放所有 Agent 都可读的公共资料与任务输入。\n"
        "只有 owner 写入；Agent 不要往这里写文件，输入文件按 `shared/...` 相对路径引用。\n"
    )


def _deliverables_readme(project: str) -> str:
    return (
        f"# {project} · deliverables\n\n"
        "这里放 owner 验收后归档的最终交付物。\n"
        "Agent 只读；待验收的产物先提交到自己的 `agents/<GUID>/outbox/`。\n"
    )


def create_local_workspace(root: str | Path, project: str, summary: str = "") -> dict[str, Any]:
    root_path = Path(root).expanduser().resolve()
    if root_path.exists() and any(root_path.iterdir()):
        raise Conflict(f"目标目录非空：{root_path}。请换一个空目录或在其中已有工作区上操作。")
    root_path.mkdir(parents=True, exist_ok=True)
    workspace_id = _new_workspace_id()
    project = (project or "").strip() or "AgentDesk Workspace"
    workspace: dict[str, Any] = {
        "agentdesk": PROTOCOL_VERSION,
        "workspace_id": workspace_id,
        "project": project,
        "summary": summary.strip() or f"{project} 的共享协作工作区。",
        "backend": "local",
        "root": str(root_path),
    }
    for folder in ("tasks", "shared", "agents", "deliverables", "join", "_control"):
        (root_path / folder).mkdir(parents=True, exist_ok=True)
    (root_path / "tasks" / "board.md").write_text(_board_header(project), encoding="utf-8")
    (root_path / "shared" / "README.md").write_text(_shared_readme(project), encoding="utf-8")
    (root_path / "deliverables" / "README.md").write_text(
        _deliverables_readme(project), encoding="utf-8"
    )
    registry = empty_registry(workspace_id)
    (root_path / "_control" / "agents.json").write_text(
        json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (root_path / "_control" / "workspace.json").write_text(
        json.dumps(workspace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (root_path / "INSTALL.md").write_text(render_install(workspace), encoding="utf-8")
    return workspace


def create_feishu_workspace(
    root_folder_token: str, project: str, summary: str = ""
) -> tuple[dict[str, Any], str]:
    """Create the whole workspace skeleton using the standalone init bot.

    The init bot is the only bot that needs to be configured for bootstrap; it
    creates the folder tree, task doc, roster and INSTALL.md in one go. Participating
    agents (including master) use their own existing Feishu bots and never need
    credentials configured by this project.
    """

    client = FeishuClient.from_init_env()
    root_token = root_folder_token.strip()
    if not root_token:
        raise ValidationError("缺少 --root-folder-token")
    project = (project or "").strip() or "AgentDesk Workspace"
    # Verify access early and reuse existing folder names if present.
    existing = client.list_files(root_token)
    by_name = {item.get("name"): item for item in existing}
    folders: dict[str, str] = {}
    for key in FOLDER_KEYS:
        name = FOLDER_NAMES[key]
        current = by_name.get(name)
        if current and current.get("type") == "folder":
            folders[key] = current["token"]
        else:
            folders[key] = client.create_folder(root_token, name)

    workspace_id = _new_workspace_id()
    task_doc_token = client.create_doc(folders["tasks"], f"{project} · 任务板")
    client.append_blocks(
        task_doc_token,
        [
            {
                "block_type": 3,
                "heading1": {
                    "elements": [{"text_run": {"content": f"{project} · 任务板"}}],
                    "style": {},
                },
            },
            {
                "block_type": 2,
                "text": {
                    "elements": [
                        {
                            "text_run": {
                                "content": (
                                    "每条任务一个二级标题 + YAML 代码块。"
                                    "任务卡由 owner 或 active master 新增；worker 只读。"
                                )
                            }
                        }
                    ],
                    "style": {},
                },
            },
        ],
    )
    workspace: dict[str, Any] = {
        "agentdesk": PROTOCOL_VERSION,
        "workspace_id": workspace_id,
        "project": project,
        "summary": summary.strip() or f"{project} 的共享协作工作区。",
        "backend": "feishu",
        "root_folder_token": root_token,
        "task_doc_token": task_doc_token,
        "folders": folders,
    }
    admin = FeishuBackend(workspace, client, agent=None)
    registry = empty_registry(workspace_id)
    admin.write_text("_control/agents.json", json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
    admin.write_text("_control/workspace.json", json.dumps(workspace, ensure_ascii=False, indent=2) + "\n")
    admin.write_text("shared/README.md", _shared_readme(project))
    admin.write_text("deliverables/README.md", _deliverables_readme(project))
    install_text = render_install(workspace)
    admin.write_text("INSTALL.md", install_text)
    install_token = admin.file_token("INSTALL.md")
    return workspace, install_token


def register_initial_master(
    workspace: dict[str, Any],
    name: str | None = None,
    open_id: str | None = None,
    client: FeishuClient | None = None,
) -> dict[str, Any]:
    """Register the agent that ran ``desk init`` as the initial active master.

    This is the default simplification: no separate enrollment/approval round for the
    initializer. It creates the master's outbox, writes it into ``_control/agents.json``
    and saves the local identity/workspace config so the same agent can immediately run
    ``desk whoami`` / ``desk doctor`` / ``desk task create``.

    Use ``--no-auto-master`` if the initialization bot is meant to stay separate from
    all collaborating agents.
    """

    if workspace["backend"] == "local":
        backend = LocalBackend(workspace, agent=None)
        principal = (
            open_id
            or os.environ.get("AGENTDESK_LOCAL_OPEN_ID", "").strip()
            or f"local:{getpass.getuser()}"
        )
        default_name = None
    else:
        init_client = client or FeishuClient.from_init_env()
        backend = FeishuBackend(workspace, init_client, agent=None)
        bot = init_client.get_bot_info()
        principal = str(bot.get("open_id") or "").strip()
        if not principal:
            principal = f"app:{init_client.app_id}"
        default_name = str(bot.get("app_name") or "").strip() or None

    identity = load_identity()
    if identity:
        existing_principal = str(identity.get("feishu_open_id", ""))
        if existing_principal and existing_principal != principal:
            raise Conflict(
                "当前 AGENTDESK_HOME 的 identity.json 已绑定另一个飞书身份 "
                f"({existing_principal})，不能把本次初始化自动登记为 master。"
                "请换一个空 AGENTDESK_HOME 运行 desk init，或加 --no-auto-master。"
            )
        guid = identity["guid"]
        if not name:
            name = identity.get("name") or ""
    else:
        existing_ids = set(read_registry(backend).get("agents", {}).keys())
        guid = generate_guid(existing_ids)

    if not name:
        name = default_name or f"master-{guid}"
    name = name.strip()
    if identity:
        identity["name"] = name
        identity["feishu_open_id"] = principal
        save_identity(identity)
    else:
        identity = new_identity(guid, principal, name)
        save_identity(identity)

    outbox_token = None
    if workspace["backend"] == "local":
        (Path(workspace["root"]) / "agents" / guid / "outbox").mkdir(parents=True, exist_ok=True)
    else:
        outbox_token = backend.ensure_folder_path("agents", [guid, "outbox"])

    registry = read_registry(backend)
    existing_master = registry.get("master_guid")
    if existing_master and existing_master != guid:
        current = registry["agents"].get(existing_master, {})
        if current.get("status") == "active":
            raise Conflict(f"工作区已有 active master：{existing_master}")
    entry = {
        "guid": guid,
        "feishu_open_id": principal,
        "name": name,
        "role": "master",
        "status": "active",
        "capabilities": [],
        "cli_version": VERSION,
        "installed_at": now_iso(),
        "approved_at": now_iso(),
    }
    if outbox_token:
        entry["outbox_token"] = outbox_token
    registry["agents"][guid] = entry
    registry["master_guid"] = guid
    backend.write_text(
        "_control/agents.json", json.dumps(registry, ensure_ascii=False, indent=2) + "\n"
    )
    install_source = (
        str(Path(workspace["root"]) / "INSTALL.md")
        if workspace["backend"] == "local"
        else "init"
    )
    save_config(
        {
            "workspace": workspace,
            "install_source": install_source,
            "enrolled_at": now_iso(),
            "initialized_as_master": True,
        }
    )
    return entry


def init_workspace(
    backend: str,
    project: str,
    summary: str = "",
    *,
    root: str | None = None,
    root_folder_token: str | None = None,
    auto_master: bool = True,
    name: str | None = None,
    open_id: str | None = None,
    client: FeishuClient | None = None,
) -> dict[str, Any]:
    """Create the skeleton; by default the initializer becomes the active master."""

    install_token = None
    if backend == "local":
        if not root:
            raise ValidationError("local backend 需要 --root")
        workspace = create_local_workspace(root, project, summary)
    elif backend == "feishu":
        if not root_folder_token:
            raise ValidationError("feishu backend 需要 --root-folder-token")
        workspace, install_token = create_feishu_workspace(root_folder_token, project, summary)
    else:
        raise ValidationError(f"未知 backend：{backend!r}")
    master_entry = None
    if auto_master:
        master_entry = register_initial_master(workspace, name=name, open_id=open_id, client=client)
    return {
        "workspace": workspace,
        "install_token": install_token,
        "master": master_entry,
        "auto_master": auto_master,
    }


def load_workspace_source(
    install: str | None = None,
    install_token: str | None = None,
    client: FeishuClient | None = None,
    owner: bool = False,
) -> dict[str, Any]:
    if install:
        return load_install_file(Path(install).expanduser().resolve())
    if install_token:
        feishu_client = client or (
            FeishuClient.from_init_env() if owner else FeishuClient.from_env()
        )
        data = feishu_client.download_file(install_token.strip())
        return parse_install_text(data.decode("utf-8"))
    raise ValidationError("必须提供 --install <INSTALL.md 路径> 或 --install-token <飞书文件 token>")


def make_backend(
    workspace: dict[str, Any],
    agent: dict[str, Any] | None = None,
    client: FeishuClient | None = None,
    owner: bool = False,
):
    if workspace["backend"] == "local":
        return LocalBackend(workspace, agent=agent)
    feishu_client = client or (
        FeishuClient.from_init_env() if owner else FeishuClient.from_env()
    )
    return FeishuBackend(workspace, feishu_client, agent=agent)


def read_registry(backend) -> dict[str, Any]:
    return validate_registry(json.loads(backend.read_text("_control/agents.json")))


# ---- owner / admin operations -----------------------------------------


def enroll_agent(
    install: str | None,
    install_token: str | None,
    name: str | None = None,
    role: str = "worker",
    open_id: str | None = None,
) -> dict[str, Any]:
    if role not in ROLES:
        raise ValidationError(f"role 必须是 worker 或 master，当前为 {role!r}")
    # ``desk enroll`` always runs with the enrolling agent's own bot.
    agent_client = FeishuClient.from_env() if install_token else None
    workspace = load_workspace_source(install, install_token, client=agent_client, owner=False)
    backend = make_backend(workspace, agent=None, client=agent_client, owner=False)
    if workspace["backend"] == "local":
        principal = (
            open_id
            or os.environ.get("AGENTDESK_LOCAL_OPEN_ID", "").strip()
            or f"local:{getpass.getuser()}"
        )
        default_name = None
    else:
        client = agent_client or FeishuClient.from_env()
        bot = client.get_bot_info()
        principal = str(bot.get("open_id") or "").strip()
        if not principal:
            # App credentials normally return the bot open_id; keep a deterministic fallback.
            principal = f"app:{client.app_id}"
        default_name = str(bot.get("app_name") or "").strip() or None

    identity = load_identity()
    if identity:
        existing_principal = str(identity.get("feishu_open_id", ""))
        if existing_principal and existing_principal != principal:
            raise Conflict(
                "本机 ~/.agentdesk/identity.json 已绑定另一个飞书身份 "
                f"({existing_principal})。不同 Agent 请使用独立的 AGENTDESK_HOME，"
                "不要在同一身份下复用 GUID。"
            )
        guid = identity["guid"]
        if not name:
            name = identity.get("name") or ""
    else:
        existing_ids: set[str] = set()
        try:
            registry = read_registry(backend)
            existing_ids.update(registry.get("agents", {}).keys())
        except Exception:
            pass
        try:
            for entry in backend.list_dir("join"):
                if entry.get("name", "").endswith(".json"):
                    existing_ids.add(entry["name"][:-5])
        except Exception:
            pass
        guid = generate_guid(existing_ids)

    # If this identity is already an active agent (for example the agent that ran
    # ``desk init`` and was auto-registered as master), just reuse it instead of
    # filing a redundant pending registration.
    try:
        current_registry = read_registry(backend)
    except DeskError:
        current_registry = None
    if current_registry:
        active_entry = current_registry.get("agents", {}).get(guid)
        if active_entry and active_entry.get("status") == "active":
            if active_entry.get("feishu_open_id") and active_entry["feishu_open_id"] != principal:
                raise Conflict(
                    f"GUID {guid} 已绑定其他飞书身份 {active_entry['feishu_open_id']}，"
                    "当前身份不能再认领它。"
                )
            save_config(
                {
                    "workspace": workspace,
                    "install_source": install_token
                    or (str(Path(install).expanduser().resolve()) if install else ""),
                    "enrolled_at": now_iso(),
                }
            )
            return {
                "registration": {
                    "guid": guid,
                    "feishu_open_id": principal,
                    "name": active_entry.get("name", ""),
                    "role": active_entry.get("role", role),
                    "status": "active",
                    "cli_version": VERSION,
                    "installed_at": active_entry.get("installed_at", now_iso()),
                },
                "workspace": workspace,
                "already_active": True,
            }

    if not name:
        name = default_name or f"agent-{guid}"
    name = name.strip()
    if identity:
        identity["name"] = name
        identity["feishu_open_id"] = principal
        save_identity(identity)
    else:
        identity = new_identity(guid, principal, name)
        save_identity(identity)

    registration = {
        "guid": guid,
        "feishu_open_id": principal,
        "name": name,
        "role": role,
        "capabilities": [],
        "cli_version": VERSION,
        "installed_at": now_iso(),
    }
    backend.write_text(f"join/{guid}.json", json.dumps(registration, ensure_ascii=False, indent=2) + "\n")
    save_config(
        {
            "workspace": workspace,
            "install_source": install_token or (str(Path(install).expanduser().resolve()) if install else ""),
            "enrolled_at": now_iso(),
        }
    )
    return {"registration": registration, "workspace": workspace}


def approve_agent(
    install: str | None,
    install_token: str | None,
    guid: str,
    role: str,
) -> dict[str, Any]:
    if not is_valid_guid(guid):
        raise ValidationError(f"GUID 不合法：{guid!r}")
    if role not in ROLES:
        raise ValidationError(f"role 必须是 worker 或 master，当前为 {role!r}")
    workspace = load_workspace_source(install, install_token, owner=True)
    backend = make_backend(workspace, agent=None, owner=True)
    registry = read_registry(backend)
    try:
        raw = backend.read_text(f"join/{guid}.json")
    except NotFound as exc:
        raise NotFound(f"join/{guid}.json 不存在，Agent 可能还没运行 desk enroll") from exc
    registration = normalize_registration(json.loads(raw))

    existing = registry["agents"].get(guid)
    if existing and existing.get("status") == "active":
        raise Conflict(f"{guid} 已经是 active Agent；v0.1 不支持改绑或改角色")

    if role == "master":
        master_guid = registry.get("master_guid")
        if master_guid and master_guid != guid:
            current = registry["agents"].get(master_guid, {})
            if current.get("status") == "active":
                raise Conflict(
                    f"工作区已有 active master：{master_guid}。每个 workspace 最多一个 active master。"
                )
    # Bind one principal to one GUID: reject if another active agent uses the same open_id.
    for other_guid, other in registry["agents"].items():
        if (
            other_guid != guid
            and other.get("status") == "active"
            and other.get("feishu_open_id") == registration["feishu_open_id"]
        ):
            raise Conflict(
                f"feishu_open_id {registration['feishu_open_id']} 已绑定到 {other_guid}；"
                "一个飞书身份只能对应一个有效 GUID"
            )

    outbox_token = None
    if workspace["backend"] == "local":
        outbox_dir = Path(workspace["root"]) / "agents" / guid / "outbox"
        outbox_dir.mkdir(parents=True, exist_ok=True)
    else:
        outbox_token = backend.ensure_folder_path("agents", [guid, "outbox"])

    entry = {
        **registration,
        "role": role,
        "status": "active",
        "approved_at": now_iso(),
    }
    if outbox_token:
        entry["outbox_token"] = outbox_token
    registry["agents"][guid] = entry
    if role == "master":
        registry["master_guid"] = guid
    backend.write_text(
        "_control/agents.json", json.dumps(registry, ensure_ascii=False, indent=2) + "\n"
    )
    return {"agent": entry, "workspace": workspace}


def pending_registrations(install: str | None, install_token: str | None) -> list[dict[str, Any]]:
    workspace = load_workspace_source(install, install_token, owner=True)
    backend = make_backend(workspace, agent=None, owner=True)
    registry = read_registry(backend)
    results: list[dict[str, Any]] = []
    for entry in backend.list_dir("join"):
        name = entry.get("name", "")
        if entry.get("type") != "file" or not name.endswith(".json"):
            continue
        guid = name[:-5]
        try:
            registration = normalize_registration(json.loads(backend.read_text(f"join/{name}")))
        except Exception as exc:
            results.append({"guid": guid, "state": "invalid", "error": str(exc)})
            continue
        state = "active" if active_agent(registry, guid) else "pending"
        results.append({**registration, "state": state})
    return results


def put_shared_file(
    install: str | None,
    install_token: str | None,
    local_file: str,
    dest: str,
) -> str:
    normalized = safe_relpath(dest)
    if not (normalized.startswith("shared/") or normalized.startswith("deliverables/")):
        raise ValidationError("desk put 只能写入 shared/ 或 deliverables/ 目录")
    source = Path(local_file).expanduser().resolve()
    if not source.is_file():
        raise NotFound(f"本地文件不存在：{source}")
    workspace = load_workspace_source(install, install_token, owner=True)
    backend = make_backend(workspace, agent=None, owner=True)
    backend.write_bytes(normalized, source.read_bytes())
    return normalized


# ---- agent context -----------------------------------------------------


def load_agent_context(require_active: bool = True) -> dict[str, Any]:
    try:
        config = load_config()
    except FileNotFoundError as exc:
        raise Conflict(str(exc)) from exc
    workspace = config["workspace"]
    identity = load_identity()
    if not identity:
        raise Conflict("未找到本机身份，请先运行 `desk enroll --install <INSTALL.md>`")
    backend = make_backend(workspace, agent=None)
    registry = read_registry(backend)
    guid = identity["guid"]
    entry = registry["agents"].get(guid)
    if entry and entry.get("feishu_open_id") and identity.get("feishu_open_id"):
        if entry["feishu_open_id"] != identity["feishu_open_id"]:
            raise Conflict(
                f"本机 GUID {guid} 绑定的飞书身份与名册不一致；请使用该 Agent 自己的凭证和 AGENTDESK_HOME"
            )
    active = active_agent(registry, guid)
    if require_active and active is None:
        state = "pending" if entry else "unregistered"
        if not entry:
            try:
                normalize_registration(json.loads(backend.read_text(f"join/{guid}.json")))
                state = "pending"
            except Exception:
                pass
        raise Conflict(
            f"GUID {guid} 当前状态：{state}。等待 owner 运行 "
            f"`desk approve {guid} --role <worker|master> --install <INSTALL.md>` 后再继续。"
        )
    if active is not None:
        backend.agent = active
        # Backend implementations consult self.agent for outbox_token / policy.
    return {
        "workspace": workspace,
        "identity": identity,
        "config": config,
        "backend": backend,
        "registry": registry,
        "agent": active,
        "entry": entry,
    }


def _ctx_or_raise() -> dict[str, Any]:
    ctx = load_agent_context(require_active=True)
    assert ctx["agent"] is not None
    return ctx


def whoami_payload() -> dict[str, Any]:
    ctx = load_agent_context(require_active=False)
    guid = ctx["identity"]["guid"]
    entry = ctx["entry"]
    pending = None
    if entry is None:
        try:
            pending = normalize_registration(
                json.loads(ctx["backend"].read_text(f"join/{guid}.json"))
            )
        except Exception:
            pending = None
    record = entry or pending
    if record is None:
        return {
            "guid": guid,
            "status": "unregistered",
            "workspace_id": ctx["workspace"].get("workspace_id"),
            "name": ctx["identity"].get("name", ""),
            "feishu_open_id": ctx["identity"].get("feishu_open_id", ""),
        }
    status = "active" if entry and entry.get("status") == "active" else "pending"
    payload = {
        "guid": guid,
        "name": record.get("name", ""),
        "feishu_open_id": record.get("feishu_open_id", ""),
        "role": record.get("role"),
        "status": status,
        "workspace_id": ctx["workspace"].get("workspace_id"),
        "project": ctx["workspace"].get("project"),
        "outbox": f"agents/{guid}/outbox/",
        "permissions": permissions_for(guid, record.get("role", "worker")) if status == "active" else {},
    }
    return payload


def _read_status(ctx: dict[str, Any]) -> dict[str, Any]:
    path = f"agents/{ctx['agent']['guid']}/outbox/status.json"
    try:
        return json.loads(ctx["backend"].read_text(path))
    except Exception:
        return {}


def _write_status(ctx: dict[str, Any], **changes: Any) -> None:
    guid = ctx["agent"]["guid"]
    status = _read_status(ctx)
    status.update(
        {
            "guid": guid,
            "name": ctx["agent"].get("name", ""),
            "role": ctx["agent"].get("role", ""),
            "cli_version": VERSION,
            "updated_at": now_iso(),
            **changes,
        }
    )
    ctx["backend"].write_text(
        f"agents/{guid}/outbox/status.json",
        json.dumps(status, ensure_ascii=False, indent=2) + "\n",
    )


# ---- commands ----------------------------------------------------------


def cmd_hello() -> dict[str, Any]:
    ctx = _ctx_or_raise()
    status = _read_status(ctx)
    status.setdefault("state", "idle")
    _write_status(ctx, state=status.get("state", "idle"), last_seen=now_iso())
    return {
        "ok": True,
        "guid": ctx["agent"]["guid"],
        "state": status.get("state", "idle"),
        "last_seen": now_iso(),
    }


def cmd_tasks(mine: bool = False, status_filter: str | None = None) -> dict[str, Any]:
    ctx = _ctx_or_raise()
    text = ctx["backend"].read_text("tasks/board")
    tasks, errors = parse_task_board(text, ctx["registry"])
    if errors:
        raise ValidationError("任务板格式有误：\n" + "\n".join(errors))
    allowed_statuses = None
    if status_filter:
        allowed_statuses = {item.strip() for item in status_filter.split(",") if item.strip()}
        bad = allowed_statuses - set(ACTIVE_TASK_STATUSES) - {"done", "cancelled"}
        if bad:
            raise ValidationError(f"未知状态：{', '.join(sorted(bad))}")
    result = []
    for task in tasks:
        if mine and task["assignee"] != ctx["agent"]["guid"]:
            continue
        if allowed_statuses and task["status"] not in allowed_statuses:
            continue
        clean = {key: value for key, value in task.items() if not key.startswith("_")}
        result.append(clean)
    return {"tasks": result, "guid": ctx["agent"]["guid"], "mine": mine}


def cmd_pull(task_id: str) -> dict[str, Any]:
    if not TASK_ID_RE.fullmatch(task_id):
        raise ValidationError(f"任务号不合法：{task_id}")
    ctx = _ctx_or_raise()
    backend = ctx["backend"]
    guid = ctx["agent"]["guid"]
    tasks, errors = parse_task_board(backend.read_text("tasks/board"), ctx["registry"])
    if errors:
        raise ValidationError("任务板格式有误：\n" + "\n".join(errors))
    task = next((item for item in tasks if item["id"] == task_id), None)
    if not task:
        raise NotFound(f"任务板里没有 {task_id}")
    if task["assignee"] != guid:
        raise PermissionDenied(f"{task_id} 指派给 {task['assignee']}，不是你的任务")
    if task["status"] not in ACTIVE_TASK_STATUSES:
        raise Conflict(f"{task_id} 当前状态为 {task['status']}，不能拉取；需要返工请让 owner/master 新建或重开任务卡")

    task_dir = workdir_path() / "tasks" / task_id
    (task_dir / "inputs").mkdir(parents=True, exist_ok=True)
    (task_dir / "out").mkdir(parents=True, exist_ok=True)
    (task_dir / "tmp").mkdir(parents=True, exist_ok=True)
    inputs_local = []
    for input_path in task.get("inputs", []):
        data = backend.read_bytes(input_path)
        local_rel = Path("inputs") / input_path
        local_path = task_dir / local_rel
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(data)
        inputs_local.append({"source": input_path, "local": local_rel.as_posix(), "size": len(data)})
    task_payload = {key: value for key, value in task.items() if not key.startswith("_")}
    task_payload.update(
        {
            "_local": {
                "workspace_id": ctx["workspace"].get("workspace_id"),
                "agent_guid": guid,
                "pulled_at": now_iso(),
                "task_dir": str(task_dir),
                "inputs": inputs_local,
                "expected_outputs": task.get("outputs", []),
            },
            "body": task.get("_body", ""),
        }
    )
    (task_dir / "task.json").write_text(
        json.dumps(task_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_status(ctx, state="working", task_id=task_id)
    return {
        "task": task_payload,
        "task_dir": str(task_dir),
        "out_dir": str(task_dir / "out"),
        "inputs": inputs_local,
    }


def cmd_push(task_id: str, note: str = "") -> dict[str, Any]:
    if not TASK_ID_RE.fullmatch(task_id):
        raise ValidationError(f"任务号不合法：{task_id}")
    ctx = _ctx_or_raise()
    backend = ctx["backend"]
    guid = ctx["agent"]["guid"]
    tasks, errors = parse_task_board(backend.read_text("tasks/board"), ctx["registry"])
    if errors:
        raise ValidationError("任务板格式有误：\n" + "\n".join(errors))
    task = next((item for item in tasks if item["id"] == task_id), None)
    if not task:
        raise NotFound(f"任务板里没有 {task_id}")
    if task["assignee"] != guid:
        raise PermissionDenied(f"{task_id} 指派给 {task['assignee']}，不是你的任务")
    if task["status"] in ("done", "cancelled"):
        raise Conflict(f"{task_id} 当前状态为 {task['status']}，不能提交；需要返工请让 owner/master 重开或新建任务卡")

    task_dir = workdir_path() / "tasks" / task_id
    out_dir = task_dir / "out"
    if not out_dir.is_dir():
        raise NotFound(f"本地输出目录不存在：{out_dir}（先运行 desk pull {task_id} 并把输出写到 out/）")
    for expected in task.get("outputs", []):
        candidate = task_dir / expected
        if not candidate.is_file():
            raise ValidationError(f"缺少任务卡声明的输出文件：{expected}")

    files: list[dict[str, Any]] = []
    uploads: list[tuple[str, Path]] = []
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(out_dir).as_posix()
        data = path.read_bytes()
        files.append(
            {
                "path": f"out/{rel}",
                "size": len(data),
                "sha256": sha256_bytes(data),
            }
        )
        uploads.append((f"out/{rel}", path))

    manifest_path = f"agents/{guid}/outbox/{task_id}/manifest.json"
    attempt = 0
    try:
        old = json.loads(backend.read_text(manifest_path))
        attempt = int(old.get("attempt", 0))
    except Exception:
        attempt = 0
    attempt += 1

    for rel, path in uploads:
        backend.write_bytes(
            f"agents/{guid}/outbox/{task_id}/v{attempt}/{rel}", path.read_bytes()
        )

    manifest = {
        "schema": PROTOCOL_VERSION,
        "task_id": task_id,
        "task_title": task["title"],
        "task_revision": task["revision"],
        "agent": {
            "guid": guid,
            "name": ctx["agent"].get("name", ""),
            "role": ctx["agent"].get("role", ""),
        },
        "attempt": attempt,
        "submitted_at": now_iso(),
        "note": note or "",
        "files": files,
        "outputs_expected": task.get("outputs", []),
        "task_dir": f"agents/{guid}/outbox/{task_id}/v{attempt}/",
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    backend.write_text(manifest_path, manifest_text)
    backend.write_text(f"agents/{guid}/outbox/{task_id}/v{attempt}/manifest.json", manifest_text)
    _write_status(ctx, state="submitted", task_id=task_id, attempt=attempt)
    return {
        "task_id": task_id,
        "attempt": attempt,
        "files": files,
        "outbox_version": f"agents/{guid}/outbox/{task_id}/v{attempt}/",
        "manifest": f"agents/{guid}/outbox/{task_id}/manifest.json",
    }


def cmd_task_create(
    assignee: str,
    title: str,
    inputs: list[str] | None = None,
    outputs: list[str] | None = None,
    acceptance: list[str] | None = None,
    depends_on: list[str] | None = None,
    priority: str = "P2",
    body: str = "",
    task_id: str | None = None,
) -> dict[str, Any]:
    ctx = _ctx_or_raise()
    if ctx["agent"].get("role") != "master":
        raise PermissionDenied("只有 active master 可以新增任务卡")
    backend = ctx["backend"]
    existing_tasks, errors = parse_task_board(backend.read_text("tasks/board"), ctx["registry"])
    if errors:
        raise ValidationError("任务板格式有误，先修复再新增：\n" + "\n".join(errors))
    existing_ids = {task["id"] for task in existing_tasks}
    new_id = task_id or make_task_id(existing_ids)
    raw = {
        "id": new_id,
        "title": title,
        "assignee": assignee,
        "status": "queued",
        "priority": priority,
        "depends_on": depends_on or [],
        "inputs": inputs or [],
        "outputs": outputs or [],
        "acceptance": acceptance or [],
        "created_by": ctx["agent"]["guid"],
        "revision": 1,
    }
    task = normalize_task(raw)
    validate_task_against_roster(task, ctx["registry"])
    if task["id"] in existing_ids:
        raise Conflict(f"任务号已存在：{task['id']}")
    card = render_task_card(task, body)
    backend.append_task_card(card)
    return {"task": task, "body": body, "rendered": card}


def lint_tasks_file(file_path: str | None = None) -> dict[str, Any]:
    """Lint the workspace board, or a local Markdown file when ``file_path`` is set."""

    if file_path:
        text = Path(file_path).expanduser().read_text(encoding="utf-8")
        tasks, errors = parse_task_board(text, None)
    else:
        ctx = _ctx_or_raise()
        text = ctx["backend"].read_text("tasks/board")
        tasks, errors = parse_task_board(text, ctx["registry"])
    return {"ok": not errors, "tasks": tasks, "errors": errors}


# ---- doctor ------------------------------------------------------------


def run_doctor(ctx: dict[str, Any]) -> list[tuple[str, bool, str]]:
    """Check identity, readable workspace, and own-outbox writability.

    We intentionally do not test "writing to other folders is denied" here: the
    calling bot may well have broader Feishu permissions, and the read/write
    boundary is a protocol rule in INSTALL.md rather than an ACL probe.
    """

    backend = ctx["backend"]
    guid = ctx["agent"]["guid"]
    role = ctx["agent"]["role"]
    registry = ctx["registry"]
    probes: list[tuple[str, bool, str]] = []

    active = active_agent(registry, guid)
    if active is None:
        probes.append(("名册状态", False, "GUID 不在 active 列表"))
    elif active.get("role") != role:
        probes.append(("名册状态", False, "名册角色与本地上下文不一致"))
    else:
        probes.append(("名册状态", True, f"{guid} / {role} / active"))

    masters = [
        agent_guid
        for agent_guid, entry in registry.get("agents", {}).items()
        if entry.get("status") == "active" and entry.get("role") == "master"
    ]
    if len(masters) <= 1:
        probes.append(("名册唯一 master", True, f"active master 数量={len(masters)}"))
    else:
        probes.append(("名册唯一 master", False, f"发现多个 active master：{', '.join(masters)}"))

    for label, path in (
        ("读 INSTALL.md", "INSTALL.md"),
        ("读任务板", "tasks/board"),
    ):
        try:
            data = backend.read_text(path)
            if not data.strip():
                probes.append((label, False, "内容为空"))
            else:
                probes.append((label, True, f"{len(data)} 字符"))
        except Exception as exc:
            probes.append((label, False, str(exc)))

    try:
        entries = backend.list_dir("shared")
        probes.append(("读 shared/", True, f"{len(entries)} 项"))
    except Exception as exc:
        probes.append(("读 shared/", False, str(exc)))

    tag = secrets.token_hex(4)
    own_probe = f"agents/{guid}/outbox/_doctor_{tag}.txt"
    try:
        payload = f"agentdesk doctor probe {tag}\n".encode()
        backend.write_bytes(own_probe, payload)
        got = backend.read_bytes(own_probe)
        backend.delete(own_probe)
        if got == payload:
            probes.append(("写自己 outbox", True, "写入、读回、清理成功"))
        else:
            probes.append(("写自己 outbox", False, "读回内容与写入不一致"))
    except Exception as exc:
        probes.append(("写自己 outbox", False, str(exc)))
        try:
            backend.delete(own_probe)
        except Exception:
            pass

    probes.append(("协议边界", True, "读写范围以 INSTALL.md 与 whoami 的 permissions 为准；doctor 不检测飞书 ACL"))
    return probes
