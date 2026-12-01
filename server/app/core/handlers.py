"""B6C 任务处理器注册表：worker 按 kind 路由；未注册类型直接失败。"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping

import psycopg


def echo(conn: psycopg.Connection, task: Mapping) -> None:
    """core.echo：只回显载荷，用于验证队列链路。"""
    return None


def insight_daily(conn: psycopg.Connection, task: Mapping) -> None:
    from datetime import date

    from app.domains.insight.application import service

    payload = task.get("payload") or {}
    store_id = payload.get("store_id") or (None if task.get("store_id") is None else str(task["store_id"]))
    if not store_id:
        raise ValueError("insight.daily 缺少 store_id")
    day = date.fromisoformat(payload["report_date"]) if payload.get("report_date") else None
    if day is None:
        raise ValueError("insight.daily 缺少 report_date")
    service.generate(conn, store_id=uuid.UUID(str(store_id)), report_date=day)


HANDLERS: dict[str, Callable[[psycopg.Connection, Mapping], None]] = {
    "core.echo": echo,
    "insight.daily": insight_daily,
}
