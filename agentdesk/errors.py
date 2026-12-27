from __future__ import annotations

"""Shared error types for AgentDesk."""


class DeskError(Exception):
    """Base class for expected, user-facing AgentDesk errors."""


class PermissionDenied(DeskError):
    """The agent or application is not allowed to perform this operation."""


class NotFound(DeskError):
    """A workspace path, task, or record does not exist."""


class Conflict(DeskError):
    """The operation conflicts with existing workspace state."""


class ValidationError(DeskError):
    """Input or workspace data does not satisfy the protocol."""


class BackendError(DeskError):
    """The storage backend returned an unexpected error."""


class FeishuError(BackendError):
    """Feishu OpenAPI returned a non-zero business code or HTTP error."""

    def __init__(self, message: str, code: int | None = None, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status