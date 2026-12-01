"""B9 票 01：四张 plt_ 表与 32 类能力注册表。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.platform.domain.capabilities import CAPABILITIES, is_registered

APPENDIX_A_COLUMNS = {
    "plt_model_calls": {
        "id", "store_id", "capability", "model", "vendor", "is_primary",
        "switch_reason", "request_digest", "response_digest", "status",
        "latency_ms", "cost_cents", "created_at", "request_summary", "response_summary",
    },
    "plt_connectors": {
        "id", "kind", "status", "capabilities", "last_ok_at", "last_error",
    },
    "plt_health_snapshots": {
        "id", "dimension", "value", "detail", "captured_at",
    },
    "plt_versions": {
        "id", "slot", "version", "updated_at",
    },
}

CONNECTOR_KINDS = ("ali1688", "daren", "designkit", "model")
CONNECTOR_STATUSES = ("configured", "not_configured", "auth_failed")
HEALTH_DIMENSIONS = ("db", "queue", "external", "model", "disk")
SLOTS = ("api", "web", "worker", "scheduler", "schema", "model", "content")
CALL_STATUSES = ("success", "failed", "mock", "manual")
DIGEST = "a" * 64

EXPECTED_INDEXES = {
    "ix_plt_model_calls_store_created",
    "ix_plt_model_calls_capability_status",
    "ux_plt_connectors_kind",
    "ix_plt_health_snapshots_captured",
    "ux_plt_versions_slot",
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
    alias = "M" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('模型店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def _call(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID | None = None,
    capability: str = "文本文案",
    is_primary: bool = True,
    switch_reason: str | None = None,
    status: str = "success",
    model: str = "gpt-4o",
    cost_cents: int = 3,
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO plt_model_calls
            (store_id, capability, model, is_primary, switch_reason,
             request_digest, response_digest, status, latency_ms, cost_cents)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 120, %s)
        RETURNING id
        """,
        (
            store_id, capability, model, is_primary, switch_reason,
            DIGEST, DIGEST, status, cost_cents,
        ),
    ).fetchone()[0]


def test_four_tables_and_columns(conn: psycopg.Connection) -> None:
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


def test_capability_registry_has_32() -> None:
    assert len(CAPABILITIES) == 32
    assert len(set(CAPABILITIES)) == 32
    assert is_registered("文本文案")
    assert not is_registered("自造能力")


def test_unregistered_capability_is_rejected(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _call(conn, store_id=store_id, capability="自造能力")
    conn.rollback()
    store_id = _store(conn)
    # 全量对库校验：Python 注册表与迁移白名单必须一致。
    for capability in CAPABILITIES:
        _call(conn, store_id=store_id, capability=capability, status="success")


def test_switch_reason_required_when_fallback(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _call(conn, store_id=store_id, is_primary=False)
    conn.rollback()
    store_id = _store(conn)
    _call(conn, store_id=store_id, is_primary=False, switch_reason="主用超时")


def test_mock_status_requires_mock_model_and_zero_cost(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _call(conn, store_id=store_id, status="mock", model="gpt-4o")
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO plt_model_calls
                (store_id, capability, model, request_digest, status, cost_cents)
            VALUES (%s, '文本文案', 'mock', %s, 'mock', 100)
            """,
            (store_id, DIGEST),
        )
    conn.rollback()
    store_id = _store(conn)
    # model=mock 不得计费，即使 status 记成 success。
    with pytest.raises(psycopg.errors.CheckViolation):
        _call(
            conn,
            store_id=store_id,
            status="success",
            model="mock",
            cost_cents=100,
        )
    conn.rollback()
    store_id = _store(conn)
    _call(conn, store_id=store_id, status="mock", model="mock", cost_cents=0)


def test_digest_must_be_sha256_hex(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO plt_model_calls
                (store_id, capability, model, request_digest, status)
            VALUES (%s, '文本文案', 'gpt-4o', '完整提示词不能落库', 'success')
            """,
            (store_id,),
        )


def test_model_and_digests_are_not_blank(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _call(conn, store_id=store_id, model="   ")
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO plt_model_calls
                (store_id, capability, model, request_digest, status)
            VALUES (%s, '文本文案', 'gpt-4o', '   ', 'success')
            """,
            (store_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO plt_model_calls
                (store_id, capability, model, request_digest, status, latency_ms)
            VALUES (%s, '文本文案', 'gpt-4o', %s, 'success', -1)
            """,
            (store_id, DIGEST),
        )


def test_call_status_and_cost_bounds(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _call(conn, store_id=store_id, status="unknown")
    conn.rollback()
    store_id = _store(conn)
    for status in CALL_STATUSES:
        mock = status == "mock"
        _call(
            conn,
            store_id=store_id,
            status=status,
            model="mock" if mock else "gpt-4o",
            cost_cents=0 if mock else 3,
        )
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO plt_model_calls
                (store_id, capability, model, request_digest, status, cost_cents)
            VALUES (%s, '文本文案', 'gpt-4o', %s, 'success', -1)
            """,
            (store_id, DIGEST),
        )


def test_connectors_are_three_states_and_unique(conn: psycopg.Connection) -> None:
    for index, kind in enumerate(CONNECTOR_KINDS):
        conn.execute(
            "INSERT INTO plt_connectors (kind, status) VALUES (%s, %s) "
            "ON CONFLICT (kind) DO UPDATE SET status = EXCLUDED.status",
            (kind, CONNECTOR_STATUSES[index % len(CONNECTOR_STATUSES)]),
        )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("INSERT INTO plt_connectors (kind, status) VALUES ('model', 'configured')")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO plt_connectors (kind, status) VALUES ('model', 'unknown')")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO plt_connectors (kind, status) VALUES ('shopify', 'configured')")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO plt_connectors (kind, status, capabilities) VALUES ('model', 'configured', '{}')"
        )


def test_health_dimensions_and_append_only(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO plt_health_snapshots (dimension, value) VALUES ('unknown', '1')"
        )
    conn.rollback()
    for dimension in HEALTH_DIMENSIONS:
        conn.execute(
            "INSERT INTO plt_health_snapshots (dimension, value) VALUES (%s, 'ok')",
            (dimension,),
        )
    snapshot_id = conn.execute(
        "SELECT id FROM plt_health_snapshots LIMIT 1"
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE plt_health_snapshots SET value = 'bad' WHERE id = %s", (snapshot_id,)
        )
    conn.rollback()
    snapshot_id = conn.execute(
        "INSERT INTO plt_health_snapshots (dimension, value) VALUES ('db', 'ok') RETURNING id"
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM plt_health_snapshots WHERE id = %s", (snapshot_id,))


def test_versions_have_seven_slots(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO plt_versions (slot, version) VALUES ('unknown', '1.0')")
    conn.rollback()
    for index, slot in enumerate(SLOTS):
        conn.execute(
            "INSERT INTO plt_versions (slot, version) VALUES (%s, %s)",
            (slot, f"1.{index}"),
        )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("INSERT INTO plt_versions (slot, version) VALUES ('api', '2.0')")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO plt_versions (slot, version) VALUES ('api', '   ')")


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names
