"""B2B 队列执行器：租约、心跳、回收上限、死信、节奏与沙箱。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.domains.listing.application import service
from app.domains.listing.infrastructure import repo

LEASE_SECONDS = 60
HEARTBEAT_SECONDS = 20
RECLAIM_LIMIT = 3
BACKOFF_BASE = 2


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


def claim(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    *,
    now: datetime | None = None,
    lease_seconds: int = LEASE_SECONDS,
) -> dict | None:
    """按店串行领取：同店有未到期的租约时不领下一条。"""
    current = _now(now)
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT 1 FROM lst_queue_items
            WHERE store_id = %s AND lease_until IS NOT NULL AND lease_until > %s
            LIMIT 1
            """,
            (store_id, current),
        )
        if cur.fetchone() is not None:
            return None
        cur.execute(
            """
            SELECT * FROM lst_queue_items
            WHERE store_id = %s AND status = 'queued'
              AND (lease_until IS NULL OR lease_until <= %s)
            ORDER BY seq
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """,
            (store_id, current),
        )
        row = cur.fetchone()
        if row is None:
            return None
        if row["attempts"] >= RECLAIM_LIMIT:
            cur.execute(
                "UPDATE lst_queue_items SET status = 'failed', last_error = '尝试次数已达上限' WHERE id = %s",
                (row["id"],),
            )
            return None
        cur.execute(
            """
            UPDATE lst_queue_items
            SET status = 'uploading', attempts = attempts + 1, lease_until = %s
            WHERE id = %s
            RETURNING *
            """,
            (current + timedelta(seconds=lease_seconds), row["id"]),
        )
        return cur.fetchone()


def heartbeat(
    conn: psycopg.Connection, item_id: uuid.UUID, *, now: datetime | None = None
) -> bool:
    current = _now(now)
    with _cursor(conn) as cur:
        cur.execute(
            """
            UPDATE lst_queue_items
            SET lease_until = %s
            WHERE id = %s AND status = 'uploading'
            """,
            (current + timedelta(seconds=HEARTBEAT_SECONDS), item_id),
        )
        return cur.rowcount > 0


def reclaim(conn: psycopg.Connection, *, now: datetime | None = None) -> int:
    current = _now(now)
    reclaimed = 0
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM lst_queue_items
            WHERE status = 'uploading' AND lease_until IS NOT NULL AND lease_until <= %s
            FOR UPDATE SKIP LOCKED
            """,
            (current,),
        )
        for row in cur.fetchall():
            reclaimed += 1
            if row["attempts"] >= RECLAIM_LIMIT:
                cur.execute(
                    "UPDATE lst_queue_items SET status = 'failed', last_error = '回收上限：已进死信' WHERE id = %s",
                    (row["id"],),
                )
            else:
                backoff = BACKOFF_BASE ** row["attempts"]
                cur.execute(
                    """
                    UPDATE lst_queue_items
                    SET status = 'queued', lease_until = %s, last_error = '租约超时，已回收'
                    WHERE id = %s
                    """,
                    (current + timedelta(seconds=backoff), row["id"]),
                )
    return reclaimed


def restart(conn: psycopg.Connection) -> int:
    """重启后残留的运行中队列项置失败并说明中断，不自动重跑。"""
    with _cursor(conn) as cur:
        cur.execute(
            """
            UPDATE lst_queue_items
            SET status = 'failed', last_error = '服务重启，执行中断，不自动重跑'
            WHERE status = 'uploading'
            RETURNING listing_id
            """
        )
        rows = cur.fetchall()
        if rows:
            cur.execute(
                """
                UPDATE lst_listings SET status = 'paused'
                WHERE id = ANY(%s) AND status IN ('submitted', 'ready')
                """,
                ([row["listing_id"] for row in rows],),
            )
        return len(rows)


def process_one(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    *,
    sandbox: bool = True,
    now: datetime | None = None,
) -> dict | None:
    current = _now(now)
    item = claim(conn, store_id, now=current)
    if item is None:
        return None
    listing = repo.get_listing(conn, item["listing_id"])
    if listing is None:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE lst_queue_items SET status = 'failed', last_error = 'Listing 不存在' WHERE id = %s",
                (item["id"],),
            )
        return {"item_id": str(item["id"]), "status": "failed"}
    try:
        result = service.run_precheck(conn, item["listing_id"])
    except Exception as exc:  # noqa: BLE001
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE lst_queue_items SET status = 'failed', last_error = %s WHERE id = %s",
                (f"执行失败：{exc}", item["id"]),
            )
        return {"item_id": str(item["id"]), "status": "failed"}
    if result["hard_fail"] > 0:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE lst_queue_items SET status = 'needs_work', last_error = '预检未过，已暂停退回' WHERE id = %s",
                (item["id"],),
            )
            cur.execute(
                "UPDATE lst_listings SET status = 'paused' WHERE id = %s",
                (item["listing_id"],),
            )
        return {"item_id": str(item["id"]), "status": "needs_work"}
    payload = dict(listing["source_snapshot"] or {})
    payload["sandbox_id"] = f"SBX-{str(item['listing_id'])[:8].upper()}"
    payload["simulated"] = True
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE lst_listings SET status = 'online', source_snapshot = %s::jsonb
            WHERE id = %s
            """,
            (Jsonb(payload), item["listing_id"]),
        )
        cur.execute(
            """
            UPDATE lst_queue_items
            SET status = 'listed', lease_until = %s, last_error = NULL
            WHERE id = %s
            """,
            (current + timedelta(seconds=item["interval_sec"]), item["id"]),
        )
    return {
        "item_id": str(item["id"]),
        "status": "listed",
        "sandbox_id": payload["sandbox_id"],
    }


def retry_failed(conn: psycopg.Connection, item_id: uuid.UUID) -> bool:
    with _cursor(conn) as cur:
        cur.execute(
            """
            UPDATE lst_queue_items
            SET status = 'queued', lease_until = NULL, last_error = NULL
            WHERE id = %s AND status = 'failed' AND attempts < 2
            """,
            (item_id,),
        )
        return cur.rowcount > 0
