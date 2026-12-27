"""Local filesystem backend.

Used for tests, demos and offline work. It enforces the same path-level permission
policy that a correctly configured Feishu workspace should enforce, so the whole
workflow can be exercised without credentials.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import NotFound, PermissionDenied, ValidationError
from ..util import safe_relpath
from .base import Backend


class LocalBackend(Backend):
    def __init__(self, workspace: dict[str, Any], agent: dict[str, Any] | None = None):
        self.workspace = workspace
        self.agent = agent
        self.root = Path(workspace["root"]).expanduser().resolve()

    # ---- path helpers -------------------------------------------------
    def _actual_rel(self, path: str) -> str:
        normalized = safe_relpath(path)
        if normalized == "tasks/board":
            return "tasks/board.md"
        return normalized

    def _abs(self, path: str) -> Path:
        rel = self._actual_rel(path)
        target = (self.root / rel).resolve()
        if self.root != target and self.root not in target.parents:
            raise ValidationError(f"路径越出了工作区：{path}")
        return target

    def _is_own_outbox(self, normalized: str) -> bool:
        assert self.agent is not None
        return normalized.startswith(f"agents/{self.agent['guid']}/outbox/")

    def _check_read(self, path: str) -> str:
        normalized = self._actual_rel(path)
        if self.agent is None:
            return normalized
        allowed = (
            normalized == "INSTALL.md"
            or normalized.startswith("tasks/")
            or normalized.startswith("shared/")
            or normalized.startswith("deliverables/")
            or normalized.startswith("join/")
            or normalized == "_control/agents.json"
        )
        parts = normalized.split("/")
        if len(parts) >= 4 and parts[0] == "agents" and parts[2] == "outbox":
            allowed = True
        if not allowed:
            raise PermissionDenied(f"当前 Agent 无权读取：{path}")
        return normalized

    def _check_write(self, path: str) -> str:
        normalized = self._actual_rel(path)
        if self.agent is None:
            return normalized
        if normalized.startswith("join/"):
            return normalized
        if normalized.startswith(f"agents/{self.agent['guid']}/outbox/"):
            return normalized
        raise PermissionDenied(f"当前 Agent 无权写入：{path}")

    # ---- Backend interface -------------------------------------------
    def read_bytes(self, path: str) -> bytes:
        normalized = self._check_read(path)
        target = self._abs(normalized)
        if not target.is_file():
            raise NotFound(f"文件不存在：{path}")
        return target.read_bytes()

    def write_bytes(self, path: str, data: bytes) -> None:
        normalized = self._check_write(path)
        target = self._abs(normalized)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def delete(self, path: str) -> None:
        normalized = self._check_write(path)
        target = self._abs(normalized)
        if not target.exists():
            raise NotFound(f"文件不存在：{path}")
        if target.is_dir():
            raise ValidationError(f"delete 只删除文件：{path}")
        target.unlink()

    def list_dir(self, path: str) -> list[dict[str, str]]:
        normalized = safe_relpath(path)
        if self.agent is not None:
            allowed = (
                normalized == "tasks"
                or normalized == "shared"
                or normalized == "deliverables"
                or normalized == "join"
                or normalized.startswith("join/")
                or normalized == f"agents/{self.agent['guid']}/outbox"
                or normalized.startswith(f"agents/{self.agent['guid']}/outbox/")
            )
            if not allowed:
                raise PermissionDenied(f"当前 Agent 无权列出目录：{path}")
        target = self._abs(normalized)
        if not target.is_dir():
            raise NotFound(f"目录不存在：{path}")
        entries = []
        for child in sorted(target.iterdir(), key=lambda item: item.name):
            if child.name.startswith("."):
                continue
            entries.append(
                {"name": child.name, "type": "folder" if child.is_dir() else "file"}
            )
        return entries

    def append_task_card(self, markdown: str) -> None:
        if self.agent is not None and self.agent.get("role") != "master":
            raise PermissionDenied("只有 active master 可以向任务板新增任务卡")
        board = self.root / "tasks" / "board.md"
        if not board.exists():
            raise NotFound("任务板不存在：tasks/board")
        existing = board.read_text(encoding="utf-8").rstrip()
        board.write_text(existing + "\n\n" + markdown.strip() + "\n", encoding="utf-8")