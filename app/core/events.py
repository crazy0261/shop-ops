"""事件（审计）写入：只追加，永不修改。

契约：
- events.type 用点分，如 task.created、llm.run、guard.blocked
- 每个写操作必须落一条 events
- events 只追加，不修改
"""

from __future__ import annotations

import json
import re
from typing import Any

from core import db
from core.errors import BadRequest, DBError

_TYPE_RE = re.compile(r"^[a-zA-Z0-9_]+(\.[a-zA-Z0-9_-]+)+$")
_JSON_LIMIT = 20000  # 单条 payload 上限，防止把整张图塞进审计表


def _dump(payload: Any) -> str:
    if payload is None:
        return "{}"
    try:
        text = json.dumps(payload, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"事件 payload 不是合法 JSON：{exc}", "payload 只用 dict/list/str/number/bool", code="E_EVENT_PAYLOAD") from exc
    if len(text) > _JSON_LIMIT:
        text = json.dumps({"_truncated": True, "_preview": text[: _JSON_LIMIT // 2]}, ensure_ascii=False)
    return text


def emit(
    type: str,
    ref_type: str | None = None,
    ref_id: Any = None,
    payload: dict | None = None,
    actor: str = "system",
    workspace_id: str | None = None,
    conn=None,
) -> int:
    """写一条事件，返回事件 id。type 必须是点分小写，如 task.created。"""
    if not _TYPE_RE.match(type or ""):
        raise BadRequest(
            f"事件类型必须是点分格式：{type!r}",
            "参考已用过的：task.created / task.started / task.done / llm.run / guard.blocked",
            code="E_EVENT_TYPE",
        )
    ws = workspace_id or _safe_workspace()
    sql = (
        "INSERT INTO events (workspace_id, type, ref_type, ref_id, payload_json, actor, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)"
    )
    try:
        return db.execute(
            sql,
            (ws, type, ref_type, None if ref_id is None else str(ref_id), _dump(payload), actor or "system", db.now_iso()),
            conn=conn,
        )
    except DBError as exc:
        exc.message = f"事件写入失败（{type}）：{exc.message}"
        exc.hint = "审计失败不应静默；检查 data/ 磁盘空间与数据库权限后重试"
        raise


def _safe_workspace() -> str:
    from core.workspace import current_workspace

    return current_workspace()


def list_events(
    limit: int = 20,
    offset: int = 0,
    type_prefix: str | None = None,
    after_id: int | None = None,
    workspace_id: str | None = None,
) -> list[dict]:
    ws = workspace_id or _safe_workspace()
    sql = "SELECT id, workspace_id, type, ref_type, ref_id, payload_json, actor, created_at FROM events WHERE workspace_id = ?"
    params: list[Any] = [ws]
    if type_prefix:
        sql += " AND type LIKE ?"
        params.append(f"{type_prefix}%")
    if after_id:
        sql += " AND id > ?"
        params.append(int(after_id))
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
    params.extend([max(1, min(int(limit), 500)), max(0, int(offset))])
    rows = db.query(sql, params)
    for row in rows:
        row["payload"] = _loads(row.pop("payload_json", None))
    return rows


def count_events(type_prefix: str | None = None, workspace_id: str | None = None) -> int:
    ws = workspace_id or _safe_workspace()
    sql = "SELECT COUNT(*) AS n FROM events WHERE workspace_id = ?"
    params: list[Any] = [ws]
    if type_prefix:
        sql += " AND type LIKE ?"
        params.append(f"{type_prefix}%")
    row = db.query_one(sql, params)
    return int(row["n"]) if row else 0


def _loads(text: str | None):
    if not text:
        return {}
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return {"_raw": text}
