"""B4 测试共用：清库、造店铺/账号与合法 payload。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import psycopg

PUB_TABLES = (
    "pub_events",
    "pub_handoffs",
    "pub_remote_status",
    "pub_receipts",
    "pub_authorizations",
    "pub_plans",
    "lst_prechecks",
)


def clean(conn: psycopg.Connection) -> None:
    conn.execute("TRUNCATE " + ", ".join(PUB_TABLES) + " CASCADE")
    conn.execute("DELETE FROM cfg_stores WHERE alias LIKE 'P4%'")
    conn.commit()


def make_store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "P4" + uuid.uuid4().hex[:6].upper()
    return conn.execute(
        """
        INSERT INTO cfg_stores (name, alias, country, status)
        VALUES ('发布店', %s, 'US', 'enabled')
        RETURNING id
        """,
        (alias,),
    ).fetchone()[0]


def make_account(
    conn: psycopg.Connection, store_id: uuid.UUID, auth_status: str = "authorized"
) -> uuid.UUID:
    handle = "@p4_" + uuid.uuid4().hex[:8]
    return conn.execute(
        """
        INSERT INTO cfg_accounts (store_id, platform_handle, auth_status)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (store_id, handle, auth_status),
    ).fetchone()[0]


def aligned(offset_minutes: int = 0) -> datetime:
    base = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    minute = (base.minute // 5) * 5
    return base.replace(minute=minute) + timedelta(minutes=offset_minutes)


def payload(**overrides) -> dict:
    body = {
        "copy": "English copy for the storage box.",
        "hashtags": ["#storage", "#home", "#organizer"],
        "media": [{"present": True, "checksum_ok": True}],
        "cover_ok": True,
        "music": "none",
        "disclosure": "none",
        "ai_label": "no",
        "product_id": str(uuid.uuid4()),
        "asset_key": "asset-" + uuid.uuid4().hex[:8],
    }
    body.update(overrides)
    return body


def make_plan(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    account_id: uuid.UUID,
    *,
    content_type: str = "video",
    channel: str = "sandbox",
    scheduled_at: datetime | None = None,
    body: dict | None = None,
    local_status: str = "draft",
) -> uuid.UUID:
    import json

    return conn.execute(
        """
        INSERT INTO pub_plans
            (store_id, account_id, plan_no, content_type, source_kind, local_status,
             version, channel, scheduled_at, timezone, country, language, payload)
        VALUES (%s, %s, %s, %s, 'manual', %s, 1, %s, %s, 'UTC', 'US', 'en',
                %s::jsonb)
        RETURNING id
        """,
        (
            store_id,
            account_id,
            "P4-" + uuid.uuid4().hex[:10],
            content_type,
            local_status,
            channel,
            scheduled_at,
            json.dumps(body or payload(), ensure_ascii=False),
        ),
    ).fetchone()[0]


def authorize_plan(conn: psycopg.Connection, plan_id: uuid.UUID, version: int = 1) -> None:
    conn.execute(
        """
        INSERT INTO pub_authorizations (plan_id, version, authorized_by, acknowledged)
        VALUES (%s, %s, '运营A', true)
        ON CONFLICT DO NOTHING
        """,
        (plan_id, version),
    )
    conn.execute("UPDATE pub_plans SET local_status = 'authorized' WHERE id = %s", (plan_id,))
