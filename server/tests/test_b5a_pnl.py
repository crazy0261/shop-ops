"""B5A 票 04：利润表（缺口行与数字行可区分、发生日汇率、择卡）。"""

from __future__ import annotations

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


def _setup(conn):
    store = support.make_store(conn)
    product = support.make_product(conn)
    support.make_cost_card(
        conn, store, product, effective_date="2026-10-01", purchase="20.00",
        first_leg="5.00", packing="5.00", source="batch-1",
    )
    support.make_cost_card(
        conn, store, product, effective_date="2026-11-01", purchase="25.00",
        first_leg="5.00", packing="5.00", source="batch-2",
    )
    support.make_settlement(
        conn, store, platform_no="S-001",
        lines=[support.line("L1", product_id=product)],
    )
    support.make_entry(
        conn, store, amount="10.00", occurred_on="2026-11-15", entry_type="ad", source="ad-1"
    )
    support.make_fx(conn, rate_date="2026-11-15", rate="7.20")
    return store, product


def test_pnl_uses_latest_card_and_occurred_day_fx(conn: psycopg.Connection) -> None:
    store, _ = _setup(conn)
    result = service.pnl(conn, store_id=store, period="2026-11")
    assert result["complete"] is True
    assert result["totals"] == {
        "revenue_cny": "648.00",
        "landed_cny": "252.00",
        "fee_cny": "43.20",
        "refund_cny": "28.80",
        "ads_cny": "72.00",
        "profit_cny": "324.00",
    }
    row = result["rows"][0]
    assert row["cost_card_source"] == "batch-2"
    assert row["landed_cost"] == "35.00"
    assert row["fx_date"] == "2026-11-15"
    assert row["fx_rate"] == "7.20000000"
    assert row["gross_profit_cny"] == "396.00"
    # 收入 = 结算净额，不含广告流水。
    assert row["net"] == "90.00"
    assert result["gaps"] == []


def test_repeat_three_times_is_identical(conn: psycopg.Connection) -> None:
    store, _ = _setup(conn)
    first = service.pnl(conn, store_id=store, period="2026-11")
    second = service.pnl(conn, store_id=store, period="2026-11")
    third = service.pnl(conn, store_id=store, period="2026-11")
    assert first["totals"] == second["totals"] == third["totals"]


def test_missing_fx_marks_incomplete_without_fallback(conn: psycopg.Connection) -> None:
    store, _ = _setup(conn)
    conn.execute("DELETE FROM fin_fx_rates")
    result = service.pnl(conn, store_id=store, period="2026-11")
    assert result["complete"] is False
    assert result["totals"]["profit_cny"] is None
    assert result["totals"]["revenue_cny"] is None or result["rows"][0]["net_cny"] is None
    kinds = {gap["kind"] for gap in result["gaps"]}
    assert "当日无汇率" in kinds


def test_missing_cost_card_marks_incomplete(conn: psycopg.Connection) -> None:
    store, _ = _setup(conn)
    conn.execute("DELETE FROM fin_cost_cards")
    result = service.pnl(conn, store_id=store, period="2026-11")
    assert result["complete"] is False
    assert result["totals"]["profit_cny"] is None
    assert {gap["kind"] for gap in result["gaps"]} == {"无生效成本卡"}


def test_missing_ads_is_a_gap_not_zero(conn: psycopg.Connection) -> None:
    store, _ = _setup(conn)
    conn.execute("DELETE FROM fin_entries")
    result = service.pnl(conn, store_id=store, period="2026-11")
    assert result["complete"] is False
    assert result["ads_complete"] is False
    assert result["totals"]["profit_cny"] is None
    assert {gap["kind"] for gap in result["gaps"]} == {"广告数据缺失"}


def test_no_settlement_is_a_gap(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    result = service.pnl(conn, store_id=store, period="2026-11")
    assert result["complete"] is False
    assert result["totals"]["profit_cny"] is None
    kinds = {gap["kind"] for gap in result["gaps"]}
    assert "缺结算单" in kinds
