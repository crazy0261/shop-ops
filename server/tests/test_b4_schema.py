"""B4 票 01：六张 pub_ 表、双状态分表与库层约束。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings

APPENDIX_A_COLUMNS = {
    "pub_plans": {
        "id", "store_id", "account_id", "plan_no", "content_type",
        "source_kind", "source_id", "local_status", "version", "channel",
        "scheduled_at", "timezone", "country", "language", "payload",
    },
    "pub_authorizations": {
        "id", "plan_id", "version", "authorized_by", "authorized_at", "acknowledged",
    },
    "pub_receipts": {
        "id", "plan_id", "platform_post_id", "raw_text", "simulated", "created_at",
    },
    "pub_remote_status": {
        "id", "plan_id", "remote_status", "raw", "fetched_at",
    },
    "pub_handoffs": {
        "id", "plan_id", "instruction", "filled_post_url", "filled_at",
    },
    "pub_events": {
        "id", "plan_id", "event", "from_status", "to_status", "detail", "created_at",
    },
}

LOCAL_STATUSES = (
    "draft", "prechecked", "ready", "authorized", "publishing",
    "published", "to_verify", "missed", "failed", "archived",
)
REMOTE_STATUSES = ("not_submitted", "processing", "success", "failed", "to_verify")
CHANNELS = ("real", "sandbox", "browser")

EXPECTED_INDEXES = {
    "ux_pub_plans_plan_no",
    "ix_pub_plans_store_status_schedule",
    "ix_pub_plans_store_schedule",
    "ix_pub_plans_store_account_schedule",
    "ux_pub_authorizations_plan_version",
    "ux_pub_receipts_plan",
    "ux_pub_remote_status_plan",
    "ux_pub_handoffs_plan",
    "ix_pub_events_plan_created",
}


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "P" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('发布店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def _plan(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    *,
    local_status: str = "draft",
    channel: str = "sandbox",
    scheduled_at: str | None = "2026-12-02 09:00:00+00",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO pub_plans
            (store_id, account_id, plan_no, content_type, source_kind,
             local_status, channel, scheduled_at, country, language)
        VALUES (%s, %s, %s, 'video', 'production', %s, %s, %s, 'US', 'en')
        RETURNING id
        """,
        (store_id, uuid.uuid4(), "P-" + uuid.uuid4().hex[:8], local_status, channel, scheduled_at),
    ).fetchone()[0]


def _authorization(conn: psycopg.Connection, plan_id: uuid.UUID, version: int = 1) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO pub_authorizations (plan_id, version, authorized_by, acknowledged)
        VALUES (%s, %s, '运营A', true)
        RETURNING id
        """,
        (plan_id, version),
    ).fetchone()[0]


def test_six_tables_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert set(APPENDIX_A_COLUMNS) <= names


def test_columns_match_appendix_a(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        """
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = ANY(%s)
        """,
        (list(APPENDIX_A_COLUMNS),),
    ).fetchall()
    actual: dict[str, set[str]] = {table: set() for table in APPENDIX_A_COLUMNS}
    for table, column in rows:
        actual[table].add(column)
    assert actual == APPENDIX_A_COLUMNS


def test_local_and_remote_status_are_separate(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    assert "local_status" in APPENDIX_A_COLUMNS["pub_plans"]
    assert "remote_status" not in APPENDIX_A_COLUMNS["pub_plans"]
    assert "remote_status" in APPENDIX_A_COLUMNS["pub_remote_status"]
    conn.execute(
        "INSERT INTO pub_remote_status (plan_id, remote_status) VALUES (%s, 'processing')",
        (plan_id,),
    )


def test_store_and_account_are_required(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute(
            """
            INSERT INTO pub_plans (account_id, plan_no, content_type, source_kind)
            VALUES (%s, %s, 'video', 'production')
            """,
            (uuid.uuid4(), "P-nostore"),
        )
    conn.rollback()
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute(
            """
            INSERT INTO pub_plans (store_id, plan_no, content_type, source_kind)
            VALUES (%s, %s, 'video', 'production')
            """,
            (store_id, "P-noaccount"),
        )


def test_plan_no_is_unique(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    _plan(conn, store_id)
    plan_no = conn.execute("SELECT plan_no FROM pub_plans LIMIT 1").fetchone()[0]
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            """
            INSERT INTO pub_plans (store_id, account_id, plan_no, content_type, source_kind)
            VALUES (%s, %s, %s, 'video', 'production')
            """,
            (store_id, uuid.uuid4(), plan_no),
        )


def test_local_status_is_ten_valued(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _plan(conn, store_id, local_status="unknown")
    conn.rollback()
    store_id = _store(conn)
    for status in LOCAL_STATUSES:
        _plan(conn, store_id, local_status=status)


def test_authorized_plan_needs_schedule(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _plan(conn, store_id, local_status="authorized", scheduled_at=None)


def test_channel_is_three_valued(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _plan(conn, store_id, channel="auto")
    conn.rollback()
    store_id = _store(conn)
    for channel in CHANNELS:
        _plan(conn, store_id, channel=channel)


def test_authorization_is_version_bound_and_acknowledged(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    _authorization(conn, plan_id, 1)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _authorization(conn, plan_id, 1)
    conn.rollback()
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO pub_authorizations (plan_id, version, authorized_by, acknowledged)
            VALUES (%s, 1, '运营A', false)
            """,
            (plan_id,),
        )


def test_receipt_and_remote_are_one_per_plan(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    conn.execute(
        "INSERT INTO pub_receipts (plan_id, platform_post_id, raw_text) VALUES (%s, 'SBX-1', '{}')",
        (plan_id,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO pub_receipts (plan_id, platform_post_id, raw_text) VALUES (%s, 'SBX-2', '{}')",
            (plan_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO pub_remote_status (plan_id, remote_status) VALUES (%s, 'unknown')",
            (plan_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    for status in REMOTE_STATUSES:
        conn.execute(
            "INSERT INTO pub_remote_status (plan_id, remote_status) VALUES (%s, %s) "
            "ON CONFLICT (plan_id) DO UPDATE SET remote_status = EXCLUDED.remote_status",
            (plan_id, status),
        )


def test_handoff_requires_post_url_when_filled(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO pub_handoffs (plan_id, instruction, filled_at) VALUES (%s, '人工发', now())",
            (plan_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    conn.execute(
        """
        INSERT INTO pub_handoffs (plan_id, instruction, filled_post_url, filled_at)
        VALUES (%s, '人工发', 'https://tiktok.com/@a/video/1', now())
        """,
        (plan_id,),
    )


def test_events_are_append_only(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    event_id = conn.execute(
        """
        INSERT INTO pub_events (plan_id, event, from_status, to_status)
        VALUES (%s, '创建', NULL, 'draft')
        RETURNING id
        """,
        (plan_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE pub_events SET event = '改' WHERE id = %s", (event_id,))
    conn.rollback()
    store_id = _store(conn)
    plan_id = _plan(conn, store_id)
    event_id = conn.execute(
        "INSERT INTO pub_events (plan_id, event) VALUES (%s, '创建') RETURNING id",
        (plan_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM pub_events WHERE id = %s", (event_id,))


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names
