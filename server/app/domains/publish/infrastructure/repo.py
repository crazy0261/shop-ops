"""B4 发布仓储：计划、预检、授权、回执、远端态与事件。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta

import psycopg
from psycopg.rows import dict_row


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


def _dump(value: Mapping) -> str:
    return json.dumps(dict(value), ensure_ascii=False, sort_keys=True)


# --------------------------------------------------------------------------
# 归属
# --------------------------------------------------------------------------
def get_store(conn: psycopg.Connection, store_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_stores WHERE id = %s", (store_id,))
        return cur.fetchone()


def list_accounts(conn: psycopg.Connection, store_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM cfg_accounts WHERE store_id = %s ORDER BY platform_handle",
            (store_id,),
        )
        return cur.fetchall()


def get_account(conn: psycopg.Connection, account_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_accounts WHERE id = %s", (account_id,))
        return cur.fetchone()


# --------------------------------------------------------------------------
# 计划
# --------------------------------------------------------------------------
def list_plans(conn: psycopg.Connection, store_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM pub_plans
            WHERE store_id = %s
            ORDER BY (local_status = 'missed') DESC, scheduled_at NULLS LAST, id
            """,
            (store_id,),
        )
        return cur.fetchall()


def get_plan(conn: psycopg.Connection, plan_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM pub_plans WHERE id = %s", (plan_id,))
        return cur.fetchone()


def insert_plan(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    account_id: uuid.UUID,
    plan_no: str,
    content_type: str,
    source_kind: str,
    source_id: uuid.UUID | None,
    channel: str,
    scheduled_at: datetime | None,
    timezone: str | None,
    country: str | None,
    language: str | None,
    payload: Mapping,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO pub_plans
                (store_id, account_id, plan_no, content_type, source_kind,
                 source_id, local_status, version, channel, scheduled_at,
                 timezone, country, language, payload)
            VALUES (%s, %s, %s, %s, %s, %s, 'draft', 1, %s, %s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (
                store_id,
                account_id,
                plan_no,
                content_type,
                source_kind,
                source_id,
                channel,
                scheduled_at,
                timezone,
                country,
                language,
                _dump(payload),
            ),
        )
        return cur.fetchone()["id"]


def update_plan(
    conn: psycopg.Connection,
    plan_id: uuid.UUID,
    *,
    account_id: uuid.UUID,
    local_status: str,
    version: int,
    scheduled_at: datetime | None,
    timezone: str | None,
    payload: Mapping,
) -> None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            UPDATE pub_plans
            SET account_id = %s, local_status = %s, version = %s,
                scheduled_at = %s, timezone = %s, payload = %s::jsonb
            WHERE id = %s
            """,
            (
                account_id,
                local_status,
                version,
                scheduled_at,
                timezone,
                _dump(payload),
                plan_id,
            ),
        )


def set_status(conn: psycopg.Connection, plan_id: uuid.UUID, status: str) -> None:
    conn.execute("UPDATE pub_plans SET local_status = %s WHERE id = %s", (status, plan_id))


def list_due(conn: psycopg.Connection, now: datetime) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM pub_plans
            WHERE local_status = 'authorized'
              AND scheduled_at IS NOT NULL
              AND scheduled_at <= %s
            ORDER BY scheduled_at
            FOR UPDATE SKIP LOCKED
            """,
            (now,),
        )
        return cur.fetchall()


# --------------------------------------------------------------------------
# 预检（复用 lst_prechecks，target_type='publish'）
# --------------------------------------------------------------------------
def upsert_precheck(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    version: int,
    items: list[dict],
    passed: bool,
) -> None:
    conn.execute(
        """
        INSERT INTO lst_prechecks (target_type, target_id, version, items, passed)
        VALUES ('publish', %s, %s, %s::jsonb, %s)
        ON CONFLICT (target_type, target_id, version)
        DO UPDATE SET items = EXCLUDED.items, passed = EXCLUDED.passed
        """,
        (plan_id, version, json.dumps(items, ensure_ascii=False), passed),
    )


def get_precheck(conn: psycopg.Connection, plan_id: uuid.UUID, version: int) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM lst_prechecks
            WHERE target_type = 'publish' AND target_id = %s AND version = %s
            """,
            (plan_id, version),
        )
        return cur.fetchone()


# --------------------------------------------------------------------------
# 授权 / 回执 / 远端 / 交接单
# --------------------------------------------------------------------------
def insert_authorization(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    version: int,
    authorized_by: str,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO pub_authorizations (plan_id, version, authorized_by, acknowledged)
            VALUES (%s, %s, %s, true)
            ON CONFLICT (plan_id, version) DO NOTHING
            RETURNING id
            """,
            (plan_id, version, authorized_by),
        )
        row = cur.fetchone()
        if row is not None:
            return row["id"]
    existing = get_authorization(conn, plan_id, version)
    assert existing is not None
    return existing["id"]


def get_authorization(conn: psycopg.Connection, plan_id: uuid.UUID, version: int) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM pub_authorizations WHERE plan_id = %s AND version = %s",
            (plan_id, version),
        )
        return cur.fetchone()


def insert_receipt(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    platform_post_id: str,
    raw_text: str,
    simulated: bool,
) -> None:
    conn.execute(
        """
        INSERT INTO pub_receipts (plan_id, platform_post_id, raw_text, simulated)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (plan_id) DO NOTHING
        """,
        (plan_id, platform_post_id, raw_text, simulated),
    )


def get_receipt(conn: psycopg.Connection, plan_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM pub_receipts WHERE plan_id = %s", (plan_id,))
        return cur.fetchone()


def upsert_remote(
    conn: psycopg.Connection, *, plan_id: uuid.UUID, remote_status: str, raw: Mapping
) -> None:
    conn.execute(
        """
        INSERT INTO pub_remote_status (plan_id, remote_status, raw, fetched_at)
        VALUES (%s, %s, %s::jsonb, now())
        ON CONFLICT (plan_id)
        DO UPDATE SET remote_status = EXCLUDED.remote_status,
                      raw = EXCLUDED.raw,
                      fetched_at = now()
        """,
        (plan_id, remote_status, _dump(raw)),
    )


def get_remote(conn: psycopg.Connection, plan_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM pub_remote_status WHERE plan_id = %s", (plan_id,))
        return cur.fetchone()


def upsert_handoff(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    instruction: str,
    filled_post_url: str | None = None,
    filled_at: datetime | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO pub_handoffs (plan_id, instruction, filled_post_url, filled_at)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (plan_id)
        DO UPDATE SET instruction = EXCLUDED.instruction,
                      filled_post_url = COALESCE(EXCLUDED.filled_post_url, pub_handoffs.filled_post_url),
                      filled_at = COALESCE(EXCLUDED.filled_at, pub_handoffs.filled_at)
        """,
        (plan_id, instruction, filled_post_url, filled_at),
    )


def get_handoff(conn: psycopg.Connection, plan_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM pub_handoffs WHERE plan_id = %s", (plan_id,))
        return cur.fetchone()


# --------------------------------------------------------------------------
# 事件
# --------------------------------------------------------------------------
def insert_event(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    event: str,
    from_status: str | None,
    to_status: str | None,
    detail: Mapping,
) -> None:
    conn.execute(
        """
        INSERT INTO pub_events
            (plan_id, event, from_status, to_status, detail, created_at)
        VALUES (%s, %s, %s, %s, %s::jsonb, clock_timestamp())
        """,
        (plan_id, event, from_status, to_status, _dump(detail)),
    )


def list_events(conn: psycopg.Connection, plan_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM pub_events WHERE plan_id = %s ORDER BY created_at, id",
            (plan_id,),
        )
        return cur.fetchall()


def latest_event(conn: psycopg.Connection, plan_id: uuid.UUID, event: str) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM pub_events
            WHERE plan_id = %s AND event = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (plan_id, event),
        )
        return cur.fetchone()


# --------------------------------------------------------------------------
# 冲突与重复
# --------------------------------------------------------------------------
def account_conflict(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    account_id: uuid.UUID,
    scheduled_at: datetime | None,
    minutes: int,
) -> bool:
    if scheduled_at is None:
        return False
    window = timedelta(minutes=minutes)
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT 1 FROM pub_plans
            WHERE id <> %s
              AND account_id = %s
              AND local_status IN ('authorized', 'publishing', 'published', 'to_verify')
              AND scheduled_at BETWEEN %s AND %s
            LIMIT 1
            """,
            (plan_id, account_id, scheduled_at - window, scheduled_at + window),
        )
        return cur.fetchone() is not None


def asset_conflict(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    asset_key: str | None,
    scheduled_at: datetime | None,
    hours: int,
) -> bool:
    if not asset_key or scheduled_at is None:
        return False
    window = timedelta(hours=hours)
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT 1 FROM pub_plans
            WHERE id <> %s
              AND payload->>'asset_key' = %s
              AND local_status IN ('authorized', 'publishing', 'published', 'to_verify')
              AND scheduled_at BETWEEN %s AND %s
            LIMIT 1
            """,
            (plan_id, asset_key, scheduled_at - window, scheduled_at + window),
        )
        return cur.fetchone() is not None


def duplicate_plan(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    account_id: uuid.UUID,
    asset_key: str | None,
) -> bool:
    if not asset_key:
        return False
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT 1 FROM pub_plans
            WHERE id <> %s
              AND account_id = %s
              AND payload->>'asset_key' = %s
              AND local_status IN ('authorized', 'publishing', 'published', 'to_verify')
            LIMIT 1
            """,
            (plan_id, account_id, asset_key),
        )
        return cur.fetchone() is not None
