"""B5A 票 03：结算单导入与对账（四类、容差、重跑幂等）。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.finance.application import service
from tests import b5a_support as support


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _import(conn, store, lines):
    return service.import_settlement(
        conn,
        store_id=store,
        body={
            "platform_no": "S-001",
            "period_start": "2026-11-01",
            "period_end": "2026-11-30",
            "currency": "USD",
            "lines": lines,
        },
    )


def test_import_is_idempotent(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    first = _import(conn, store, [support.line("L1")])
    assert first["created"] is True
    second = _import(conn, store, [support.line("L1")])
    assert second["created"] is False
    assert second["id"] == first["id"]
    assert conn.execute("SELECT count(*) FROM fin_settlements").fetchone()[0] == 1


def test_reconcile_four_diffs_and_match_rate(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    lines = [support.line(f"L{i}") for i in range(1, 6)]
    _import(conn, store, lines)
    support.make_entry(conn, store, amount="90.00", occurred_on="2026-11-16")
    support.make_entry(conn, store, amount="90.00", occurred_on="2026-11-17")
    support.make_entry(conn, store, amount="96.00", occurred_on="2026-11-15")
    support.make_entry(conn, store, amount="100.00", occurred_on="2026-11-15")

    result = service.reconcile(conn, store_id=store, period="2026-11")
    assert result["total_count"] == 5
    assert result["matched_count"] == 1
    assert result["diff_counts"] == {
        "fee_diff": 1,
        "no_entry": 1,
        "amount_mismatch": 1,
        "date_diff": 1,
    }
    assert result["match_rate"] == "0.2000"
    assert result["below_threshold"] is True
    assert len(result["details"]) == 5


def test_rerun_creates_new_batch_and_old_is_readable(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    _import(conn, store, [support.line("L1")])
    support.make_entry(conn, store, amount="90.00", occurred_on="2026-11-15")
    first = service.reconcile(conn, store_id=store, period="2026-11")
    second = service.reconcile(conn, store_id=store, period="2026-11")
    assert first["run_id"] != second["run_id"]
    old = service.run_detail(conn, store_id=store, run_id=first["run_id"])
    assert old["total_count"] == 1
    assert conn.execute("SELECT count(*) FROM fin_reconcile_runs").fetchone()[0] == 2


def test_reconcile_is_store_isolated(conn: psycopg.Connection) -> None:
    store_a = support.make_store(conn)
    store_b = support.make_store(conn)
    _import(conn, store_a, [support.line("L1")])
    support.make_entry(conn, store_a, amount="90.00", occurred_on="2026-11-15")
    result = service.reconcile(conn, store_id=store_b, period="2026-11")
    assert result["total_count"] == 0
    assert result["match_rate"] is None


def test_entry_source_is_unique_per_store(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    support.make_entry(conn, store, amount="1.00", occurred_on="2026-11-01", source="same")
    with pytest.raises(psycopg.errors.UniqueViolation):
        support.make_entry(conn, store, amount="2.00", occurred_on="2026-11-02", source="same")
    conn.rollback()
