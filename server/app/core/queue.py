"""数据库队列：行级租约领取。B0 只做领取与完成，心跳与回收留给 B6。"""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

DEFAULT_LEASE_SECONDS = 60
DEFAULT_MAX_ATTEMPTS = 3


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row)


def default_max_attempts(kind: str) -> int:
    """发布类任务失败即失败，不允许自动重试（R-11）。"""
    return 1 if kind == "publish" or kind.startswith("publish.") else DEFAULT_MAX_ATTEMPTS


def enqueue(
    conn: psycopg.Connection,
    *,
    kind: str,
    payload: Mapping | None = None,
    store_id: UUID | None = None,
    max_attempts: int | None = None,
) -> UUID:
    row = conn.execute(
        """
        INSERT INTO core_tasks (kind, payload, store_id, max_attempts)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (
            kind,
            psycopg.types.json.Jsonb(dict(payload or {})),
            store_id,
            max_attempts if max_attempts is not None else default_max_attempts(kind),
        ),
    ).fetchone()
    assert row is not None
    return row["id"]


def claim_one(
    conn: psycopg.Connection,
    *,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> Mapping | None:
    """领取一条 pending 任务；没有可领取任务时立即返回 None。"""
    return conn.execute(
        """
        WITH picked AS (
            SELECT id
            FROM core_tasks
            WHERE status = 'pending'
            ORDER BY created_at
            FOR UPDATE SKIP LOCKED
            LIMIT 1
        )
        UPDATE core_tasks AS t
        SET status = 'running',
            lease_owner = %s,
            lease_until = now() + make_interval(secs => %s),
            heartbeat_at = now(),
            updated_at = now()
        FROM picked
        WHERE t.id = picked.id
        RETURNING t.id, t.kind, t.payload, t.lease_until
        """,
        (worker_id, lease_seconds),
    ).fetchone()


def complete(conn: psycopg.Connection, task_id: UUID) -> None:
    conn.execute(
        """
        UPDATE core_tasks
        SET status = 'done', lease_owner = NULL, lease_until = NULL, updated_at = now()
        WHERE id = %s
        """,
        (task_id,),
    )
