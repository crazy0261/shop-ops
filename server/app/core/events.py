"""B6C 事件写入：与业务同事务，只追加，不自行提交。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

import psycopg

DELIVERY_PENDING = "pending"
DELIVERY_DELIVERED = "delivered"
DELIVERY_FAILED = "failed"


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
    if not name.strip():
        raise ValueError("事件名不能为空")
    if not aggregate_type.strip():
        raise ValueError("聚合类型不能为空")
    body = dict(payload or {})
    # 先序列化一次，避免不可序列化的内容进库时才报错。
    encoded = json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)
    row = conn.execute(
        """
        INSERT INTO core_events
            (name, aggregate_type, aggregate_id, store_id, payload, delivery_status)
        VALUES (%s, %s, %s, %s, %s::jsonb, %s)
        RETURNING id
        """,
        (name, aggregate_type, aggregate_id, store_id, encoded, DELIVERY_PENDING),
    ).fetchone()
    return row[0]
