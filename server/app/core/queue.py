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
              AND (lease_until IS NULL OR lease_until <= now())
              AND attempts < max_attempts
            ORDER BY created_at
            FOR UPDATE SKIP LOCKED
            LIMIT 1
        )
        UPDATE core_tasks AS t
        SET status = 'running',
            attempts = t.attempts + 1,
            lease_owner = %s,
            lease_until = now() + make_interval(secs => %s),
            heartbeat_at = now(),
            updated_at = now()
        FROM picked
        WHERE t.id = picked.id
        RETURNING t.id, t.kind, t.payload, t.lease_until, t.attempts, t.max_attempts,
                  t.reclaim_count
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


# --------------------------------------------------------------------------
# B6C：心跳、回收、死信、人工重排与重启语义
# --------------------------------------------------------------------------
MAX_RECLAIMS = 3
MAX_BACKOFF_SECONDS = 300


def backoff_seconds(reclaim_count: int) -> int:
    """R-10：指数退避且有上限。"""
    return min(2 ** max(reclaim_count, 1), MAX_BACKOFF_SECONDS)


def renew_lease(
    conn: psycopg.Connection,
    task_id: UUID,
    *,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """R-08：心跳续租；只有持有者能续。"""
    row = conn.execute(
        """
        UPDATE core_tasks
        SET lease_until = now() + make_interval(secs => %s),
            heartbeat_at = now(),
            updated_at = now()
        WHERE id = %s AND status = 'running' AND lease_owner = %s
        RETURNING id
        """,
        (lease_seconds, task_id, worker_id),
    ).fetchone()
    return row is not None


def fail_task(
    conn: psycopg.Connection,
    task_id: UUID,
    *,
    error_kind: str,
    message: str,
) -> None:
    """R-11：失败即失败，等人重排；发布类绝不自动重试。"""
    conn.execute(
        """
        UPDATE core_tasks
        SET status = 'failed',
            lease_owner = NULL,
            lease_until = NULL,
            last_error = %s,
            error_kind = %s,
            updated_at = now()
        WHERE id = %s
        """,
        (message[:2000], error_kind[:100], task_id),
    )


def reclaim_expired(conn: psycopg.Connection) -> dict[str, list[str]]:
    """R-09/R-10：租约过期回收；第 3 次进死信；回收后带退避。"""
    rows = conn.execute(
        """
        SELECT id, reclaim_count
        FROM core_tasks
        WHERE status = 'running' AND lease_until IS NOT NULL AND lease_until < now()
        FOR UPDATE SKIP LOCKED
        """
    ).fetchall()
    dead: list[str] = []
    requeued: list[str] = []
    for row in rows:
        next_count = int(row["reclaim_count"]) + 1
        if next_count >= MAX_RECLAIMS:
            conn.execute(
                """
                UPDATE core_tasks
                SET status = 'dead', reclaim_count = %s,
                    lease_owner = NULL, lease_until = NULL,
                    last_error = '回收 3 次仍失联，进死信', error_kind = 'reclaimed',
                    updated_at = now()
                WHERE id = %s
                """,
                (MAX_RECLAIMS, row["id"]),
            )
            dead.append(str(row["id"]))
        else:
            conn.execute(
                """
                UPDATE core_tasks
                SET status = 'pending', reclaim_count = %s,
                    lease_owner = NULL, lease_until = now() + make_interval(secs => %s),
                    heartbeat_at = NULL, error_kind = 'reclaimed',
                    last_error = '租约过期被回收',
                    updated_at = now()
                WHERE id = %s
                """,
                (next_count, backoff_seconds(next_count), row["id"]),
            )
            requeued.append(str(row["id"]))
    return {"requeued": requeued, "dead": dead}


def interrupt_running(conn: psycopg.Connection) -> int:
    """R-12：重启时残留运行中标中断，不自动重跑。"""
    rows = conn.execute(
        """
        UPDATE core_tasks
        SET status = 'interrupted', lease_owner = NULL, lease_until = NULL,
            updated_at = now()
        WHERE status = 'running'
        RETURNING id
        """
    ).fetchall()
    return len(rows)


def retry_task(conn: psycopg.Connection, task_id: UUID) -> bool:
    """人工重排：失败 / 中断 / 死信 → 排队；尝试清零，回收次数保留。"""
    row = conn.execute(
        """
        UPDATE core_tasks
        SET status = 'pending', attempts = 0, lease_owner = NULL, lease_until = NULL,
            heartbeat_at = NULL, last_error = NULL, updated_at = now()
        WHERE id = %s AND status IN ('failed', 'interrupted', 'dead')
        RETURNING id
        """,
        (task_id,),
    ).fetchone()
    return row is not None
