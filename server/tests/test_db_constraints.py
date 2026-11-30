"""票 03：七张表与关键约束逐条验证（非法写入必须被数据库拒绝）。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest

from app.config import load_settings


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _alias() -> str:
    return "S" + uuid.uuid4().hex[:8]


def _insert_store(
    conn: psycopg.Connection,
    *,
    alias: str | None = None,
    country: str = "US",
    status: str = "enabled",
    is_test: bool = False,
) -> uuid.UUID:
    row = conn.execute(
        """
        INSERT INTO cfg_stores (name, alias, country, status, is_test)
        VALUES ('测试店', %s, %s, %s, %s)
        RETURNING id
        """,
        (alias or _alias(), country, status, is_test),
    ).fetchone()
    assert row is not None
    return row[0]


def test_alias_is_unique_ignoring_case(conn: psycopg.Connection) -> None:
    alias = _alias()
    _insert_store(conn, alias=alias)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _insert_store(conn, alias=alias.upper())


def test_alias_longer_than_twelve_is_rejected(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_store(conn, alias="X" * 13)


def test_country_must_not_be_blank(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_store(conn, country="   ")


def test_store_status_is_two_valued(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_store(conn, status="deleted")


def test_is_test_cannot_be_cleared(conn: psycopg.Connection) -> None:
    store_id = _insert_store(conn, is_test=True)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE cfg_stores SET is_test = false WHERE id = %s",
            (store_id,),
        )


def test_session_expires_at_is_required(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute(
            "INSERT INTO core_sessions (token_digest, expires_at) VALUES (%s, NULL)",
            (uuid.uuid4().hex,),
        )


def test_session_token_digest_is_unique(conn: psycopg.Connection) -> None:
    digest = uuid.uuid4().hex
    expires = datetime.now(timezone.utc) + timedelta(hours=12)
    conn.execute(
        "INSERT INTO core_sessions (token_digest, expires_at) VALUES (%s, %s)",
        (digest, expires),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO core_sessions (token_digest, expires_at) VALUES (%s, %s)",
            (digest, expires),
        )


def test_event_delivery_status_is_three_valued(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO core_events (name, aggregate_type, aggregate_id, delivery_status)
            VALUES ('demo.event', 'demo', %s, 'unknown')
            """,
            (uuid.uuid4(),),
        )


def _insert_event(conn: psycopg.Connection) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO core_events (name, aggregate_type, aggregate_id)
        VALUES ('demo.event', 'demo', %s)
        RETURNING id
        """,
        (uuid.uuid4(),),
    ).fetchone()[0]


def test_event_is_append_only(conn: psycopg.Connection) -> None:
    event_id = _insert_event(conn)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE core_events SET name = 'changed' WHERE id = %s", (event_id,))
    conn.rollback()
    event_id = _insert_event(conn)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM core_events WHERE id = %s", (event_id,))


def test_task_status_is_seven_valued(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO core_tasks (kind, status) VALUES ('demo.task', 'unknown')"
        )


def test_task_reclaim_count_is_capped(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO core_tasks (kind, reclaim_count) VALUES ('demo.task', 4)"
        )


def test_publish_task_cannot_auto_retry(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO core_tasks (kind, max_attempts) VALUES ('publish.execute', 2)"
        )


def test_file_fingerprint_is_unique(conn: psycopg.Connection) -> None:
    fingerprint = uuid.uuid4().hex
    conn.execute(
        """
        INSERT INTO core_files (fingerprint, size_bytes, mime, path, owner_domain)
        VALUES (%s, 1, 'image/png', 'a/b.png', 'sourcing')
        """,
        (fingerprint,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            """
            INSERT INTO core_files (fingerprint, size_bytes, mime, path, owner_domain)
            VALUES (%s, 1, 'image/png', 'a/c.png', 'sourcing')
            """,
            (fingerprint,),
        )


def test_gap_kind_is_three_valued(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO core_gaps (kind, scope, ref_id) VALUES ('other', 'daily', 'x')"
        )


def test_gap_is_deduplicated_even_without_a_date(conn: psycopg.Connection) -> None:
    ref = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO core_gaps (kind, scope, ref_id, for_date) VALUES ('metric', 'daily', %s, NULL)",
        (ref,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO core_gaps (kind, scope, ref_id, for_date) VALUES ('metric', 'daily', %s, NULL)",
            (ref,),
        )
    conn.rollback()
    explicit = date(2026, 12, 1)
    conn.execute(
        "INSERT INTO core_gaps (kind, scope, ref_id, for_date) VALUES ('field', 'listing', %s, %s)",
        (ref, explicit),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO core_gaps (kind, scope, ref_id, for_date) VALUES ('field', 'listing', %s, %s)",
            (ref, explicit),
        )


def test_audit_is_append_only(conn: psycopg.Connection) -> None:
    audit_id = conn.execute(
        """
        INSERT INTO core_audits (actor_kind, action, object_type, field_digest)
        VALUES ('user', 'rotate', 'cfg_credentials', 'sha256:abc')
        RETURNING id
        """
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM core_audits WHERE id = %s", (audit_id,))
