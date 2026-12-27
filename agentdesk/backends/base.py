"""Storage backend interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Backend(ABC):
    """A minimal file + task-board abstraction shared by local and Feishu modes."""

    workspace: dict[str, Any]
    agent: dict[str, Any] | None

    @abstractmethod
    def read_bytes(self, path: str) -> bytes:
        raise NotImplementedError

    def read_text(self, path: str) -> str:
        return self.read_bytes(path).decode("utf-8")

    @abstractmethod
    def write_bytes(self, path: str, data: bytes) -> None:
        raise NotImplementedError

    def write_text(self, path: str, text: str) -> None:
        self.write_bytes(path, text.encode("utf-8"))

    @abstractmethod
    def delete(self, path: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def list_dir(self, path: str) -> list[dict[str, str]]:
        """Return ``[{"name": ..., "type": "file"|"folder"}, ...]``."""

        raise NotImplementedError

    def exists(self, path: str) -> bool:
        try:
            self.read_bytes(path)
            return True
        except Exception:
            return False

    @abstractmethod
    def append_task_card(self, markdown: str) -> None:
        raise NotImplementedError