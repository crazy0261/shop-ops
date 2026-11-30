"""B6C 事件写入：与业务同事务，只追加，不自行提交。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from typing import Any

import psycopg

DELIVERY_PENDING = "pending"
DELIVERY_DELIVERED = "delivered"
DELIVERY_FAILED = "failed"


def _row_id(row: Any) -> uuid.UUID:
    """兼容 tuple 行与 dict_row 两种连接工厂。"""
    if isinstance(row, Mapping):
        return row["id"]
    return row[0]


def record(
    conn: psycopg.Connection,
    *,
    name: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    store_id: uuid.UUID | None = None,
    payload: Mapping | None = None,
) -> uuid.UUID:
    """在调用方事务内写一条事件；调用方负责 commit / rollback。"""
    name = name.strip()
    aggregate_type = aggregate_type.strip()
    if not name:
        raise ValueError("事件名不能为空")
    if not aggregate_type:
        raise ValueError("聚合类型不能为空")
    if payload is not None and not isinstance(payload, Mapping):
        raise ValueError("事件 payload 必须是对象（Mapping），不能是数组或标量")
    body = dict(payload or {})
    # 不做 default=str：不可序列化的对象必须显式失败，不能悄悄字符串化。
    encoded = json.dumps(body, ensure_ascii=False, sort_keys=True)
    row = conn.execute(
        """
        INSERT INTO core_events
            (name, aggregate_type, aggregate_id, store_id, payload, delivery_status)
        VALUES (%s, %s, %s, %s, %s::jsonb, %s)
        RETURNING id
        """,
        (name, aggregate_type, aggregate_id, store_id, encoded, DELIVERY_PENDING),
    ).fetchone()
    return _row_id(row)
