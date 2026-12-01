"""B5B 票 04：日报生成、T-1、幂等与启动回填。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date, timedelta

import psycopg
import pytest

from app.config import load_settings
from app.domains.insight.application import service
from tests import b5b_support as support

REPORT = date(2026, 11, 30)
TODAY = date(2026, 12, 1)


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _seed(conn):
    store = support.make_store(conn)
    products = [support.make_product(conn, f"商品{i}") for i in range(1, 9)]
    window = [REPORT - timedelta(days=offset) for offset in range(1, 8)]
    for index, product in enumerate(products):
        support.make_metric(
            conn, store, product, REPORT,
            gmv="10.00", orders=2, visitors=100, ad_spend="1.00", source_row=f"md#{index}",
        )
        for day_index, day in enumerate(window):
            if day_index < 2:
                continue
            support.make_metric(
                conn, store, product, day,
                gmv="10.00", orders=2, visitors=100, ad_spend="1.00",
            )
    support.make_refund_settlement(conn, store, day=REPORT, refund="60.00", gmv="1000.00")
    return store, products


def test_generate_uses_t1_cohort_and_real_baseline_days(conn: psycopg.Connection) -> None:
    store, _ = _seed(conn)
    report = service.generate(conn, store_id=store, report_date=REPORT, today=TODAY)
    assert report["status"] == "generated"
    assert report["baseline"]["product_count"] == 8
    assert report["baseline"]["metrics"]["gmv"]["days"] == 5
    assert report["kpis"]["gmv"]["current"] == "80.00"
    assert report["kpis"]["gmv"]["baseline"] == "80.00"
    codes = [item["rule_code"] for item in report["diagnostics"]]
    assert "refund_high" in codes
    assert 1 <= len(report["things"]) <= 3


def test_today_is_rejected(conn: psycopg.Connection) -> None:
    store, _ = _seed(conn)
    with pytest.raises(service.InsightBadRequest):
        service.generate(conn, store_id=store, report_date=TODAY, today=TODAY)


def test_no_metrics_produces_no_data_report(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    report = service.generate(conn, store_id=store, report_date=REPORT, today=TODAY)
    assert report["status"] == "no_data"
    assert "no_data" in report["headline"]
    assert report["diagnostics"][0]["rule_code"] == "no_data"
    assert any(gap["kind"] == "no_data" for gap in report["gaps"])


def test_generate_three_times_keeps_one_report(conn: psycopg.Connection) -> None:
    store, _ = _seed(conn)
    first = service.generate(conn, store_id=store, report_date=REPORT, today=TODAY)
    second = service.generate(conn, store_id=store, report_date=REPORT, today=TODAY)
    third = service.generate(conn, store_id=store, report_date=REPORT, today=TODAY)
    assert first["kpis"] == second["kpis"] == third["kpis"]
    assert conn.execute("SELECT count(*) FROM ins_reports").fetchone()[0] == 1
    diag_counts = [len(item["diagnostics"]) for item in (first, second, third)]
    assert diag_counts[0] == diag_counts[1] == diag_counts[2]


def test_backfill_three_days_only_and_idempotent(conn: psycopg.Connection) -> None:
    store, _ = _seed(conn)
    first = service.backfill(conn, store_id=store, today=TODAY)
    assert first["created"] == ["2026-11-30", "2026-11-29", "2026-11-28"]
    second = service.backfill(conn, store_id=store, today=TODAY)
    assert second["created"] == []
    assert set(second["skipped"]) == {"2026-11-30", "2026-11-29", "2026-11-28"}
    with pytest.raises(service.InsightNotFound):
        service.report_detail(conn, store_id=store, report_date="2026-11-27")


def test_diagnostic_trace_has_current_and_baseline_rows(conn: psycopg.Connection) -> None:
    store, _ = _seed(conn)
    report = service.generate(conn, store_id=store, report_date=REPORT, today=TODAY)
    diagnostic_id = report["diagnostics"][0]["id"]
    trace = service.diagnostic_detail(conn, diagnostic_id)
    assert trace["current_rows"]
    assert trace["baseline_rows"]
    assert all(row["source_row"] is not None for row in trace["current_rows"])
    assert all(row["role"] in ("current", "baseline") for row in trace["current_rows"] + trace["baseline_rows"])


def test_store_isolation(conn: psycopg.Connection) -> None:
    store, _ = _seed(conn)
    service.generate(conn, store_id=store, report_date=REPORT, today=TODAY)
    other = support.make_store(conn)
    with pytest.raises(service.InsightNotFound):
        service.report_detail(conn, store_id=other, report_date=REPORT)
