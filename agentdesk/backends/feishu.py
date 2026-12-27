"""Feishu OpenAPI backend.

The backend maps workspace-relative paths onto Feishu Drive folder/document tokens.
It deliberately uses the calling agent's own ``tenant_access_token``; isolation comes
from Feishu folder/document permissions, not from a broker in this process.
"""

from __future__ import annotations

import json
import json as _json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

from ..errors import (
    BackendError,
    FeishuError,
    NotFound,
    PermissionDenied,
    ValidationError,
)
from ..tasks import card_to_docx_blocks
from ..util import safe_relpath
from .base import Backend

DEFAULT_BASE_URL = "https://open.feishu.cn/open-apis"
PERMISSION_CODES = {1063002, 1063004, 1063005, 1254002, 1254003, 1770032, 131006}


class _UrllibResponse:
    """Tiny response shim so the client can also run from a stdlib-only zip."""

    def __init__(self, status_code: int, headers: dict[str, str], content: bytes):
        self.status_code = status_code
        self.headers = {key.lower(): value for key, value in headers.items()}
        self.content = content

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.content.decode("utf-8"))


class _UrllibSession:
    """A minimal requests-like transport built on ``urllib.request``.

    Supporting only the exact shapes used by ``FeishuClient`` keeps the CLI free of
    third-party HTTP dependencies, which is what makes the embedded zip portable into
    an intranet environment that can only reach Feishu.
    """

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        timeout: int = 60,
    ) -> _UrllibResponse:
        headers = dict(headers or {})
        if params:
            query = urllib.parse.urlencode(
                {key: value for key, value in params.items() if value is not None}
            )
            url = f"{url}{'&' if '?' in url else '?'}{query}"
        body: bytes | None = None
        if json is not None:
            body = _json.dumps(json, ensure_ascii=False).encode("utf-8")
            headers.setdefault("Content-Type", "application/json; charset=utf-8")
        elif files:
            boundary = "----AgentDeskBoundary" + uuid.uuid4().hex
            chunks: list[bytes] = []
            for key, value in (data or {}).items():
                chunks.append(
                    (
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                        f"{value}\r\n"
                    ).encode("utf-8")
                )
            for field, spec in files.items():
                filename, content, content_type = spec
                chunks.append(
                    (
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                        f"Content-Type: {content_type}\r\n\r\n"
                    ).encode("utf-8")
                )
                chunks.append(content if isinstance(content, bytes) else bytes(content))
                chunks.append(b"\r\n")
            chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
            body = b"".join(chunks)
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return _UrllibResponse(
                    response.status,
                    dict(response.headers.items()),
                    response.read(),
                )
        except urllib.error.HTTPError as exc:
            content = exc.read() if hasattr(exc, "read") else b""
            return _UrllibResponse(
                exc.code,
                dict(exc.headers.items()) if exc.headers else {},
                content,
            )
        except urllib.error.URLError as exc:
            raise FeishuError(f"访问飞书接口失败：{exc.reason}") from exc

    def post(self, url: str, *, json: Any = None, timeout: int = 30, **kwargs: Any) -> _UrllibResponse:
        return self.request("POST", url, json=json, timeout=timeout, **kwargs)


class FeishuClient:
    def __init__(
        self,
        app_id: str,
        app_secret: str,
        base_url: str = DEFAULT_BASE_URL,
        session: Any | None = None,
    ):
        self.app_id = app_id
        self.app_secret = app_secret
        self.base_url = base_url.rstrip("/")
        self.session = session or _UrllibSession()
        self._token: str | None = None
        self._token_expires_at = 0.0

    @classmethod
    def from_env(cls) -> "FeishuClient":
        """Credentials of the calling Agent's own Feishu bot.

        Falls back to the initialization bot env vars so the agent that ran
        ``desk init`` can act as the initial master without duplicating credentials.
        """

        app_id = (
            os.environ.get("FEISHU_APP_ID", "").strip()
            or os.environ.get("AGENTDESK_INIT_APP_ID", "").strip()
        )
        app_secret = (
            os.environ.get("FEISHU_APP_SECRET", "").strip()
            or os.environ.get("AGENTDESK_INIT_APP_SECRET", "").strip()
        )
        if not app_id or not app_secret:
            raise ValidationError(
                "缺少当前 Agent 的飞书机器人凭证：请设置 FEISHU_APP_ID/FEISHU_APP_SECRET，"
                "或由初始化机器人复用 AGENTDESK_INIT_APP_ID/AGENTDESK_INIT_APP_SECRET"
            )
        return cls(app_id, app_secret)

    @classmethod
    def from_init_env(cls) -> "FeishuClient":
        """Credentials of the owner's standalone initialization bot.

        Only ``desk init`` and owner-side workspace maintenance use this bot. It is
        intentionally separate from the agents' own bots (including ``master``).
        For convenience, ``FEISHU_APP_ID/SECRET`` is used as a fallback.
        """

        app_id = (
            os.environ.get("AGENTDESK_INIT_APP_ID", "").strip()
            or os.environ.get("FEISHU_APP_ID", "").strip()
        )
        app_secret = (
            os.environ.get("AGENTDESK_INIT_APP_SECRET", "").strip()
            or os.environ.get("FEISHU_APP_SECRET", "").strip()
        )
        if not app_id or not app_secret:
            raise ValidationError(
                "缺少初始化机器人凭证：请设置 AGENTDESK_INIT_APP_ID 与 AGENTDESK_INIT_APP_SECRET"
                "（或回退使用 FEISHU_APP_ID/FEISHU_APP_SECRET）。这只用于 desk init 与 owner 维护，"
                "不需要配给参与协作的 Agent。"
            )
        return cls(app_id, app_secret)

    def tenant_token(self, force: bool = False) -> str:
        import time

        if not force and self._token and time.time() < self._token_expires_at - 60:
            return self._token
        url = f"{self.base_url}/auth/v3/tenant_access_token/internal"
        response = self.session.post(
            url,
            json={"app_id": self.app_id, "app_secret": self.app_secret},
            timeout=30,
        )
        try:
            body = response.json()
        except Exception as exc:
            raise FeishuError(f"获取 tenant_access_token 失败：HTTP {response.status_code}") from exc
        if response.status_code >= 400 or body.get("code", 0) != 0:
            raise FeishuError(
                f"获取 tenant_access_token 失败：{body.get('msg', response.text)}",
                code=body.get("code"),
                status=response.status_code,
            )
        self._token = body.get("tenant_access_token") or body.get("data", {}).get("tenant_access_token")
        if not self._token:
            raise FeishuError("tenant_access_token 响应里没有 token")
        expire = body.get("expire", 7200) or 7200
        self._token_expires_at = time.time() + int(expire)
        return self._token

    def _is_permission_error(self, status: int, code: Any, message: str) -> bool:
        if status == 403:
            return True
        if code in PERMISSION_CODES:
            return True
        lowered = (message or "").lower()
        return any(word in lowered for word in ("permission", "forbidden", "无权限", "权限不足"))

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        timeout: int = 60,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.tenant_token()}"}
        url = f"{self.base_url}{path}"
        response = self.session.request(
            method,
            url,
            headers=headers,
            params=params,
            json=json_body,
            data=data,
            files=files,
            timeout=timeout,
        )
        try:
            body = response.json()
        except Exception:
            if response.status_code >= 400:
                raise FeishuError(
                    f"飞书接口返回 HTTP {response.status_code}：{response.text[:300]}",
                    status=response.status_code,
                ) from None
            raise FeishuError("飞书接口返回了非 JSON 响应")
        code = body.get("code", 0)
        message = body.get("msg") or body.get("message") or ""
        if response.status_code >= 400 or code != 0:
            if self._is_permission_error(response.status_code, code, message):
                raise PermissionDenied(f"飞书权限不足：{message or 'permission denied'} (code={code})")
            raise FeishuError(
                f"飞书接口错误：{message or response.text[:300]} (code={code}, HTTP {response.status_code})",
                code=code,
                status=response.status_code,
            )
        return body

    def request_raw(self, method: str, path: str, **kwargs: Any) -> bytes:
        headers = {"Authorization": f"Bearer {self.tenant_token()}"}
        url = f"{self.base_url}{path}"
        timeout = kwargs.pop("timeout", 120)
        response = self.session.request(method, url, headers=headers, timeout=timeout, **kwargs)
        content_type = response.headers.get("content-type", "")
        body = None
        if response.status_code >= 400 or "application/json" in content_type:
            try:
                body = response.json()
            except Exception:
                body = None
            if isinstance(body, dict):
                code = body.get("code")
                message = body.get("msg") or body.get("message") or ""
                if response.status_code >= 400 or code not in (0, None):
                    if self._is_permission_error(response.status_code, code, message):
                        raise PermissionDenied(f"飞书权限不足：{message} (code={code})")
                    raise FeishuError(
                        f"飞书接口错误：{message or response.text[:300]} (code={code}, HTTP {response.status_code})",
                        code=code,
                        status=response.status_code,
                    )
        if response.status_code >= 400:
            raise FeishuError(f"下载失败：HTTP {response.status_code}")
        # A successful download can legitimately have content-type application/json
        # (for example join/<guid>.json or manifest.json); return the raw bytes intact.
        return response.content

    # ---- Drive --------------------------------------------------------
    def create_folder(self, parent_token: str, name: str) -> str:
        body = self.request(
            "POST",
            "/drive/v1/files/create_folder",
            json_body={"name": name, "folder_token": parent_token},
        )
        token = body.get("data", {}).get("token")
        if not token:
            raise FeishuError("create_folder 响应缺少 token")
        return token

    def list_files(self, folder_token: str) -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {"folder_token": folder_token, "page_size": 200}
            if page_token:
                params["page_token"] = page_token
            body = self.request("GET", "/drive/v1/files", params=params)
            data = body.get("data", {})
            files.extend(data.get("files", []) or [])
            if not data.get("has_more"):
                break
            page_token = data.get("next_page_token") or data.get("page_token")
            if not page_token:
                break
        return files

    def upload_file(self, folder_token: str, name: str, data: bytes) -> str:
        fields = {
            "file_name": name,
            "parent_type": "explorer",
            "parent_node": folder_token,
            "size": str(len(data)),
        }
        files = {"file": (name, data, "application/octet-stream")}
        body = self.request("POST", "/drive/v1/files/upload_all", data=fields, files=files)
        token = body.get("data", {}).get("file_token")
        if not token:
            raise FeishuError("upload_all 响应缺少 file_token")
        return token

    def download_file(self, file_token: str) -> bytes:
        return self.request_raw("GET", f"/drive/v1/files/{file_token}/download")

    def delete_file(self, file_token: str) -> None:
        self.request("DELETE", f"/drive/v1/files/{file_token}", params={"type": "file"})

    # ---- Docx ---------------------------------------------------------
    def create_doc(self, folder_token: str, title: str) -> str:
        body = self.request(
            "POST",
            "/docx/v1/documents",
            json_body={"folder_token": folder_token, "title": title},
        )
        document = body.get("data", {}).get("document", {})
        token = document.get("document_id") or document.get("token")
        if not token:
            raise FeishuError("create_doc 响应缺少 document_id")
        return token

    def get_blocks(self, document_id: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {"page_size": 500, "document_revision_id": -1}
            if page_token:
                params["page_token"] = page_token
            body = self.request(
                "GET", f"/docx/v1/documents/{document_id}/blocks", params=params
            )
            data = body.get("data", {})
            items.extend(data.get("items", []) or [])
            if not data.get("has_more"):
                break
            page_token = data.get("page_token") or data.get("next_page_token")
            if not page_token:
                break
        return items

    def append_blocks(self, document_id: str, blocks: list[dict[str, Any]]) -> None:
        self.request(
            "POST",
            f"/docx/v1/documents/{document_id}/blocks/{document_id}/children",
            params={"document_revision_id": -1},
            json_body={"children": blocks},
        )

    # ---- App ----------------------------------------------------------
    def get_bot_info(self) -> dict[str, Any]:
        body = self.request("GET", "/bot/v3/info")
        bot = body.get("bot") or body.get("data", {}).get("bot") or body.get("data") or {}
        if not isinstance(bot, dict):
            raise FeishuError("bot/v3/info 响应格式异常")
        return bot


# ---- docx <-> markdown ------------------------------------------------

def _elements_text(container: dict[str, Any]) -> str:
    elements = container.get("elements") or []
    parts: list[str] = []
    for element in elements:
        if not isinstance(element, dict):
            continue
        if "text_run" in element:
            parts.append(str(element["text_run"].get("content", "")))
        elif "mention_doc" in element:
            parts.append(str(element["mention_doc"].get("title", "")))
        elif "equation" in element:
            parts.append(str(element["equation"].get("content", "")))
    return "".join(parts)


def docx_blocks_to_markdown(items: list[dict[str, Any]]) -> str:
    """Convert the small subset of docx blocks used by AgentDesk to Markdown."""

    by_id = {item.get("block_id"): item for item in items if item.get("block_id")}
    ordered: list[dict[str, Any]] = []
    root = next((item for item in items if item.get("block_type") == 1), None)
    if root and root.get("block_id") in by_id:
        visited: set[str] = set()

        def walk(block_id: str) -> None:
            if block_id in visited or block_id not in by_id:
                return
            visited.add(block_id)
            block = by_id[block_id]
            ordered.append(block)
            for child_id in block.get("children") or []:
                walk(child_id)

        walk(root["block_id"])
    else:
        ordered = list(items)

    chunks: list[str] = []
    for block in ordered:
        block_type = block.get("block_type")
        if block_type == 1:
            continue
        if block_type == 2:
            text = _elements_text(block.get("text") or {})
            if text:
                chunks.append(text)
        elif isinstance(block_type, int) and 3 <= block_type <= 11:
            level = block_type - 2
            key = f"heading{level}"
            text = _elements_text(block.get(key) or {})
            chunks.append(f"{'#' * min(level, 6)} {text}".rstrip())
        elif block_type == 12:
            chunks.append(f"- {_elements_text(block.get('bullet') or {})}".rstrip())
        elif block_type == 13:
            chunks.append(f"1. {_elements_text(block.get('ordered') or {})}".rstrip())
        elif block_type == 14:
            code = _elements_text(block.get("code") or {})
            chunks.append(f"```\n{code}\n```")
        elif block_type == 15:
            chunks.append(f"> {_elements_text(block.get('quote') or {})}".rstrip())
        elif block_type == 22:
            chunks.append("---")
        else:
            payload = block.get("text") or block.get("code")
            if isinstance(payload, dict):
                text = _elements_text(payload)
                if text:
                    chunks.append(text)
    return "\n\n".join(chunks).strip() + "\n"


class FeishuBackend(Backend):
    def __init__(self, workspace: dict[str, Any], client: FeishuClient, agent: dict[str, Any] | None = None):
        self.workspace = workspace
        self.client = client
        self.agent = agent
        self.folders = workspace["folders"]
        self.task_doc_token = workspace["task_doc_token"]
        self.root_folder_token = workspace["root_folder_token"]
        self._folder_cache: dict[str, str] = {}

    # ---- folder helpers ----------------------------------------------
    def _find_child(self, folder_token: str, name: str, want_type: str | None = None) -> dict[str, Any] | None:
        for item in self.client.list_files(folder_token):
            if item.get("name") == name:
                item_type = item.get("type")
                if want_type is None or item_type == want_type:
                    return item
        return None

    def _walk_folder(self, base_token: str, parts: list[str]) -> str:
        token = base_token
        for part in parts:
            key = f"{token}/{part}"
            if key in self._folder_cache:
                token = self._folder_cache[key]
                continue
            child = self._find_child(token, part, "folder")
            if not child:
                raise NotFound(f"飞书文件夹不存在：{part}")
            token = child["token"]
            self._folder_cache[key] = token
        return token

    def ensure_folder_path(self, folder_key: str, parts: list[str]) -> str:
        """Admin helper: map a folder key (agents/shared/...) to a nested folder token."""

        token = self.folders[folder_key]
        for part in parts:
            key = f"{token}/{part}"
            if key in self._folder_cache:
                token = self._folder_cache[key]
                continue
            child = self._find_child(token, part, "folder")
            if child:
                token = child["token"]
            else:
                token = self.client.create_folder(token, part)
            self._folder_cache[key] = token
        return token

    def _ensure_nested(self, base_token: str, parts: list[str]) -> str:
        token = base_token
        for part in parts:
            key = f"{token}/{part}"
            if key in self._folder_cache:
                token = self._folder_cache[key]
                continue
            child = self._find_child(token, part, "folder")
            if child:
                token = child["token"]
            else:
                token = self.client.create_folder(token, part)
            self._folder_cache[key] = token
        return token

    # ---- path -> folder/file token ------------------------------------
    def _split_base(self, path: str) -> tuple[str, str]:
        """Return ``(base_folder_token, rest)`` for a non-board workspace path."""

        normalized = safe_relpath(path)
        if normalized == "INSTALL.md":
            return self.root_folder_token, "INSTALL.md"
        if normalized in ("_control/agents.json", "_control/workspace.json"):
            return self.folders["control"], normalized.split("/", 1)[1]
        if normalized.startswith("_control/"):
            raise PermissionDenied("_control 目录只允许访问 agents.json 与 workspace.json")
        if normalized in ("tasks", "shared", "deliverables", "join"):
            return self.folders[normalized], ""
        for prefix in ("tasks/", "shared/", "deliverables/", "join/"):
            if normalized.startswith(prefix):
                key = prefix.rstrip("/")
                return self.folders[key], normalized[len(prefix):]
        if normalized == "agents":
            return self.folders["agents"], ""
        if normalized.startswith("agents/"):
            parts = normalized.split("/")
            if len(parts) < 3 or parts[2] != "outbox":
                raise PermissionDenied(f"agents 下只开放 outbox：{path}")
            guid = parts[1]
            rest = "/".join(parts[3:])
            if self.agent and guid == self.agent.get("guid") and self.agent.get("outbox_token"):
                return self.agent["outbox_token"], rest
            token = self._walk_folder(self.folders["agents"], [guid, "outbox"])
            return token, rest
        raise PermissionDenied(f"不支持的工作区路径：{path}")

    def _file_token(self, path: str) -> str:
        base_token, rest = self._split_base(path)
        parts = [part for part in rest.split("/") if part]
        if not parts:
            raise ValidationError(f"需要文件路径：{path}")
        folder = self._walk_folder(base_token, parts[:-1]) if len(parts) > 1 else base_token
        child = self._find_child(folder, parts[-1], "file")
        if not child:
            raise NotFound(f"飞书文件不存在：{path}")
        return child["token"]

    def _folder_token(self, path: str) -> str:
        normalized = safe_relpath(path)
        if normalized == "agents":
            return self.folders["agents"]
        if normalized.startswith("agents/"):
            parts = normalized.split("/")
            if len(parts) == 3 and parts[2] == "outbox":
                guid = parts[1]
                if self.agent and guid == self.agent.get("guid") and self.agent.get("outbox_token"):
                    return self.agent["outbox_token"]
                return self._walk_folder(self.folders["agents"], [guid, "outbox"])
        base_token, rest = self._split_base(normalized)
        parts = [part for part in rest.split("/") if part]
        return self._walk_folder(base_token, parts) if parts else base_token

    def file_token(self, path: str) -> str:
        """Resolve a workspace file path to its Feishu file token."""

        return self._file_token(safe_relpath(path))

    # ---- Backend interface -------------------------------------------
    def read_bytes(self, path: str) -> bytes:
        normalized = safe_relpath(path)
        if normalized == "tasks/board":
            items = self.client.get_blocks(self.task_doc_token)
            return docx_blocks_to_markdown(items).encode("utf-8")
        token = self._file_token(normalized)
        return self.client.download_file(token)

    def write_bytes(self, path: str, data: bytes) -> None:
        normalized = safe_relpath(path)
        if normalized == "tasks/board":
            raise PermissionDenied("任务板是飞书文档，只能通过 `desk task create` 追加任务卡")
        base_token, rest = self._split_base(normalized)
        parts = [part for part in rest.split("/") if part]
        if not parts:
            raise ValidationError(f"需要文件路径：{path}")
        folder = self._ensure_nested(base_token, parts[:-1]) if len(parts) > 1 else base_token
        new_token = self.client.upload_file(folder, parts[-1], data)
        # Feishu upload creates a new file; remove the previous file with the same name.
        try:
            for item in self.client.list_files(folder):
                if (
                    item.get("name") == parts[-1]
                    and item.get("type") == "file"
                    and item.get("token") != new_token
                ):
                    self.client.delete_file(item["token"])
        except Exception:
            # The new file is already uploaded; cleanup is best effort.
            pass
        self._folder_cache.pop(f"{folder}/{parts[-1]}", None)

    def delete(self, path: str) -> None:
        normalized = safe_relpath(path)
        if normalized == "tasks/board":
            raise PermissionDenied("不能删除任务板")
        self.client.delete_file(self._file_token(normalized))

    def list_dir(self, path: str) -> list[dict[str, str]]:
        normalized = safe_relpath(path)
        token = self._folder_token(normalized)
        return [
            {
                "name": str(item.get("name", "")),
                "type": "folder" if item.get("type") == "folder" else "file",
            }
            for item in self.client.list_files(token)
        ]

    def append_task_card(self, markdown: str) -> None:
        if self.agent is not None and self.agent.get("role") != "master":
            raise PermissionDenied("只有 active master 可以向任务板新增任务卡")
        blocks = card_to_docx_blocks(markdown)
        self.client.append_blocks(self.task_doc_token, blocks)