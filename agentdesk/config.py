"""Local identity and workspace configuration.

``$AGENTDESK_HOME`` defaults to ``~/.agentdesk``. Identity (GUID + Feishu principal)
is kept separately from the current workspace config so an agent can reinstall the
CLI without changing its GUID.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .util import dump_json, load_json, now_iso


def agentdesk_home() -> Path:
    return Path(os.environ.get("AGENTDESK_HOME", "~/.agentdesk")).expanduser()


def identity_path() -> Path:
    return agentdesk_home() / "identity.json"


def config_path() -> Path:
    return agentdesk_home() / "config.json"


def workdir_path() -> Path:
    return agentdesk_home() / "work"


def load_identity() -> dict[str, Any] | None:
    path = identity_path()
    if not path.exists():
        return None
    return load_json(path)


def save_identity(identity: dict[str, Any]) -> None:
    dump_json(identity_path(), identity)


def load_config() -> dict[str, Any]:
    path = config_path()
    if not path.exists():
        raise FileNotFoundError(
            f"未找到工作区配置：{path}。先运行 `desk enroll` 加入工作区。"
        )
    return load_json(path)


def save_config(config: dict[str, Any]) -> None:
    dump_json(config_path(), config)


def new_identity(guid: str, feishu_open_id: str, name: str) -> dict[str, Any]:
    return {
        "guid": guid,
        "feishu_open_id": feishu_open_id,
        "name": name,
        "created_at": now_iso(),
    }