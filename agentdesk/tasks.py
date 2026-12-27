"""Task board parsing, validation and rendering.

A board is a Feishu docx (or a Markdown file in the local backend). Each task card is
a level-2 heading whose first token is the task id, followed by one fenced YAML block
and optional free-form prose.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from .guid import ALPHABET, is_valid_guid
from .models import ACTIVE_TASK_STATUSES, TASK_STATUSES, active_agent
from .util import safe_relpath, today_stamp

TASK_ID_RE = re.compile(r"^T-[A-Za-z0-9_-]{3,}$")
TASK_HEADING_RE = re.compile(r"^##\s+(T-[A-Za-z0-9_-]+)(?:\s+(.*))?$")
ANY_H2_RE = re.compile(r"^##\s+")

TASK_FIELDS_ORDER = [
    "id",
    "title",
    "assignee",
    "status",
    "priority",
    "depends_on",
    "inputs",
    "outputs",
    "acceptance",
    "created_by",
    "revision",
]

INPUT_PREFIXES = ("shared/", "agents/", "deliverables/")


class TaskCardError(ValueError):
    pass


def _strip_fences(lines: list[str]) -> tuple[str | None, str]:
    """Extract the first fenced code block; the rest is prose body."""

    yaml_chunks: list[str] | None = None
    body_lines: list[str] = []
    in_fence = False
    for line in lines:
        stripped = line.strip()
        if not in_fence and stripped.startswith("```"):
            in_fence = True
            yaml_chunks = []
            continue
        if in_fence:
            if stripped == "```":
                in_fence = False
                continue
            if yaml_chunks is not None:
                yaml_chunks.append(line)
            continue
        body_lines.append(line)
    if yaml_chunks is None:
        return None, "\n".join(body_lines).strip()
    if in_fence:
        raise TaskCardError("任务卡的 YAML 代码块没有闭合")
    return "\n".join(yaml_chunks).strip(), "\n".join(body_lines).strip()


def extract_task_cards(markdown: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Pull raw task cards out of a Markdown board.

    Returns ``(cards, errors)`` where each card has ``heading_id``, ``heading_title``,
    ``raw`` (YAML text), ``data`` (parsed YAML or None), ``body``.
    """

    cards: list[dict[str, Any]] = []
    errors: list[str] = []
    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        match = TASK_HEADING_RE.match(lines[index])
        if not match:
            index += 1
            continue
        heading_id = match.group(1)
        heading_title = (match.group(2) or "").strip()
        section: list[str] = []
        cursor = index + 1
        while cursor < len(lines) and not ANY_H2_RE.match(lines[cursor]):
            section.append(lines[cursor])
            cursor += 1
        card: dict[str, Any] = {
            "heading_id": heading_id,
            "heading_title": heading_title,
            "raw": None,
            "data": None,
            "body": "",
        }
        try:
            raw, body = _strip_fences(section)
            card["body"] = body
            if raw is None:
                errors.append(f"{heading_id}: 缺少 YAML 任务卡代码块")
            else:
                card["raw"] = raw
                parsed = yaml.safe_load(raw)
                if not isinstance(parsed, dict):
                    errors.append(f"{heading_id}: YAML 任务卡必须是映射")
                else:
                    card["data"] = parsed
        except TaskCardError as exc:
            errors.append(f"{heading_id}: {exc}")
        except yaml.YAMLError as exc:
            errors.append(f"{heading_id}: YAML 解析失败：{exc}")
        cards.append(card)
        index = cursor
    return cards, errors


def _as_string_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise TaskCardError(f"{field} 必须是列表")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise TaskCardError(f"{field} 的每一项必须是非空字符串")
        result.append(item.strip())
    return result


def normalize_task(raw: dict[str, Any], heading_id: str | None = None) -> dict[str, Any]:
    """Validate the task fields independent of any board or roster."""

    if not isinstance(raw, dict):
        raise TaskCardError("任务卡必须是映射")
    task = dict(raw)
    task_id = task.get("id")
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        raise TaskCardError(f"id 不合法：{task_id!r}")
    if heading_id and task_id != heading_id:
        raise TaskCardError(f"标题里的任务号 {heading_id} 与 YAML 的 id {task_id} 不一致")
    title = task.get("title")
    if not isinstance(title, str) or not title.strip():
        raise TaskCardError("title 不能为空")
    assignee = task.get("assignee")
    if not is_valid_guid(assignee):
        raise TaskCardError("assignee 必须是 8 位小写短 GUID，不能填名字")
    status = task.get("status")
    if status not in TASK_STATUSES:
        raise TaskCardError(f"status 必须是 {', '.join(TASK_STATUSES)} 之一")
    priority = task.get("priority", "P2")
    if not isinstance(priority, str) or not priority.strip():
        raise TaskCardError("priority 必须是非空字符串，例如 P0/P1/P2")
    created_by = task.get("created_by")
    if not isinstance(created_by, str) or not created_by.strip():
        raise TaskCardError("created_by 不能为空（owner 或 master 的 GUID）")
    revision = task.get("revision", 1)
    if not isinstance(revision, int) or revision < 1:
        raise TaskCardError("revision 必须是大于等于 1 的整数")

    inputs = _as_string_list(task.get("inputs", []), "inputs")
    for item in inputs:
        normalized = safe_relpath(item)
        if not normalized.startswith(INPUT_PREFIXES):
            raise TaskCardError(
                f"inputs 路径必须以 shared/、agents/ 或 deliverables/ 开头：{item}"
            )
        if normalized != item:
            raise TaskCardError(f"inputs 路径需要规范化为：{normalized}")

    outputs = _as_string_list(task.get("outputs", []), "outputs")
    for item in outputs:
        normalized = safe_relpath(item)
        if not normalized.startswith("out/"):
            raise TaskCardError(f"outputs 路径必须是任务目录下 out/ 开头：{item}")
        if normalized != item:
            raise TaskCardError(f"outputs 路径需要规范化为：{normalized}")

    acceptance = _as_string_list(task.get("acceptance", []), "acceptance")
    if not acceptance:
        raise TaskCardError("acceptance 至少需要一条可验证的验收标准")

    depends_on = _as_string_list(task.get("depends_on", []), "depends_on")
    for dep in depends_on:
        if not TASK_ID_RE.fullmatch(dep):
            raise TaskCardError(f"depends_on 里的任务号不合法：{dep}")
        if dep == task_id:
            raise TaskCardError("任务不能依赖自己")

    normalized = dict(task)
    normalized.update(
        {
            "id": task_id,
            "title": title.strip(),
            "assignee": assignee,
            "status": status,
            "priority": priority.strip(),
            "depends_on": depends_on,
            "inputs": inputs,
            "outputs": outputs,
            "acceptance": acceptance,
            "created_by": created_by.strip(),
            "revision": revision,
        }
    )
    return normalized


def validate_task_against_roster(task: dict[str, Any], roster: dict[str, Any] | None) -> None:
    if not roster:
        return
    if active_agent(roster, task["assignee"]) is None:
        raise TaskCardError(f"assignee {task['assignee']} 不是名册中 active 的 Agent")
    creator = task.get("created_by")
    if creator != "owner":
        if not (is_valid_guid(creator) and active_agent(roster, creator)):
            raise TaskCardError("created_by 必须是 owner 或名册里 active 的 Agent GUID")


def parse_task_board(
    markdown: str, roster: dict[str, Any] | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse and validate a whole board. Returns ``(tasks, errors)``."""

    raw_cards, errors = extract_task_cards(markdown)
    tasks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in raw_cards:
        if card["data"] is None:
            continue
        try:
            task = normalize_task(card["data"], heading_id=card["heading_id"])
            validate_task_against_roster(task, roster)
        except TaskCardError as exc:
            errors.append(f"{card['heading_id']}: {exc}")
            continue
        if task["id"] in seen:
            errors.append(f"{task['id']}: 任务号重复")
            continue
        seen.add(task["id"])
        task["_body"] = card.get("body", "")
        tasks.append(task)
    for task in tasks:
        for dep in task.get("depends_on", []):
            if dep not in seen:
                errors.append(f"{task['id']}: depends_on 引用了不存在的任务 {dep}")
    # Strip internal body before returning? Keep it; callers use _body for rendering.
    return tasks, errors


def render_task_card(task: dict[str, Any], body: str = "") -> str:
    normalized = normalize_task(task)
    ordered = {key: normalized[key] for key in TASK_FIELDS_ORDER if key in normalized}
    for key, value in normalized.items():
        if key not in ordered and not key.startswith("_"):
            ordered[key] = value
    yaml_text = yaml.safe_dump(ordered, sort_keys=False, allow_unicode=True).strip()
    lines = [f"## {normalized['id']} {normalized['title']}", "", "```yaml", yaml_text, "```"]
    if body.strip():
        lines.extend(["", body.strip()])
    return "\n".join(lines) + "\n"


def make_task_id(existing_ids: set[str] | None = None) -> str:
    import secrets

    existing = existing_ids or set()
    for _ in range(1000):
        suffix = "".join(secrets.choice(ALPHABET) for _ in range(4)).upper()
        task_id = f"T-{today_stamp()}-{suffix}"
        if task_id not in existing:
            return task_id
    raise RuntimeError("unable to generate a unique task id")


def is_active_status(status: str) -> bool:
    return status in ACTIVE_TASK_STATUSES


def card_to_docx_blocks(markdown: str) -> list[dict[str, Any]]:
    """Convert one rendered task card into Feishu docx block payloads.

    Kept next to the Markdown renderer so the two representations cannot drift.
    """

    cards, errors = extract_task_cards(markdown)
    if errors or len(cards) != 1 or cards[0]["data"] is None:
        raise TaskCardError(f"无法把任务卡转成飞书文档块：{errors or '缺少任务卡'}")
    card = cards[0]
    title = f"{card['heading_id']} {card['heading_title']}".strip()
    blocks: list[dict[str, Any]] = [
        {
            "block_type": 4,
            "heading2": {
                "elements": [{"text_run": {"content": title}}],
                "style": {},
            },
        },
        {
            "block_type": 14,
            "code": {
                "elements": [{"text_run": {"content": card["raw"] or ""}}],
                "style": {"language": 1},
            },
        },
    ]
    if card["body"]:
        blocks.append(
            {
                "block_type": 2,
                "text": {
                    "elements": [{"text_run": {"content": card["body"]}}],
                    "style": {},
                },
            }
        )
    return blocks