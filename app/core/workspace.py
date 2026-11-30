"""工作区（租户）解析：P0 只有 demo，但所有读写都带 workspace_id，切多租户不动业务代码。

取工作区的优先级：
1) 显式 set_current_workspace()（worker / 脚本）
2) 请求头 X-Workspace-Id 或 ?workspace_id=
3) 配置 WORKBENCH_WORKSPACE（默认 demo）
"""

from __future__ import annotations

import re
from contextvars import ContextVar, Token
from typing import Any

from config import settings
from core import db
from core.errors import BadRequest, NotFound

WS_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")

_current: ContextVar[str | None] = ContextVar("workspace_id", default=None)


def _from_request() -> str | None:
    try:
        from flask import has_request_context, request
    except Exception:  # pragma: no cover - 非 Flask 环境
        return None
    if not has_request_context():
        return None
    header = request.headers.get("X-Workspace-Id")
    if header:
        return header.strip()
    arg = request.args.get("workspace_id")
    if arg:
        return arg.strip()
    return None


def current_workspace() -> str:
    explicit = _current.get()
    if explicit:
        return explicit
    requested = _from_request()
    candidate = requested or settings.DEFAULT_WORKSPACE
    if not WS_ID_RE.match(candidate):
        raise BadRequest(
            f"工作区 id 不合法：{candidate}",
            "工作区 id 只能是字母/数字/下划线/短横线，最长 40 字符",
            code="E_WORKSPACE_BAD_ID",
        )
    return candidate


def resolve_workspace(required: bool = True) -> str:
    """取工作区并校验它存在（读业务数据前用这个）。"""
    ws = current_workspace()
    row = db.query_one("SELECT id FROM workspaces WHERE id = ?", (ws,))
    if row is None and required:
        known = [r["id"] for r in list_workspaces()]
        raise NotFound(
            f"工作区不存在：{ws}",
            f"已存在的工作区：{', '.join(known) or '无'}；先建工作区或改 X-Workspace-Id",
            code="E_WORKSPACE_UNKNOWN",
        )
    return ws


def set_current_workspace(workspace_id: str) -> Token:
    return _current.set(workspace_id)


def reset_workspace(token: Token) -> None:
    _current.reset(token)


def list_workspaces() -> list[dict[str, Any]]:
    return db.query("SELECT id, name, created_at, is_test FROM workspaces ORDER BY created_at")


def ensure_workspace(workspace_id: str, name: str = "", is_test: bool = True) -> dict:
    """建工作区（幂等）。多租户切换时前端调 POST /api/v1/m0/workspace_ensure。"""
    if not WS_ID_RE.match(workspace_id or ""):
        raise BadRequest(
            f"工作区 id 不合法：{workspace_id}",
            "字母/数字/下划线/短横线，最长 40 字符",
            code="E_WORKSPACE_BAD_ID",
        )
    existing = db.query_one("SELECT id, name, created_at, is_test FROM workspaces WHERE id = ?", (workspace_id,))
    if existing:
        return existing
    db.execute(
        "INSERT INTO workspaces (id, name, created_at, is_test) VALUES (?, ?, ?, ?)",
        (workspace_id, name or workspace_id, db.now_iso(), 1 if is_test else 0),
    )
    return db.query_one("SELECT id, name, created_at, is_test FROM workspaces WHERE id = ?", (workspace_id,)) or {}


def stats(workspace_id: str | None = None) -> dict:
    ws = workspace_id or current_workspace()
    counts = {}
    for table in ("products", "media_assets", "listings", "publish_jobs", "content_items", "tasks", "events"):
        row = db.query_one(f"SELECT COUNT(*) AS n FROM {table} WHERE workspace_id = ?", (ws,))
        counts[table] = int(row["n"]) if row else 0
    return {"workspace_id": ws, "counts": counts}
