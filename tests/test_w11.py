"""W11 经营与广告验收：T-1 指标、3 天日报、诊断溯源、GMV Max 口径、缺失不估算。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import db
from modules.m8_insight import report


@pytest.fixture(autouse=True)
def clean_insight_tables():
    report.ensure_schema()
    for table in (
        "m8_reports", "m8_data_gaps", "metrics_daily", "products", "stores", "accounts",
        "publish_jobs", "content_items", "media_assets", "listings",
    ):
        db.execute(f"DELETE FROM {table}")
    yield


def test_seed_generates_three_daily_reports():
    seed = report.seed_demo("demo")
    assert seed["metrics_rows"] == 21
    reports = report.list_reports("demo", 10)
    assert len(reports) == 3
    for row in reports:
        assert row["no_data"] == 0
        assert row["generated_at"]


def test_report_numbers_equal_metrics_daily_sums():
    report.seed_demo("demo")
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    payload = report.get_report("demo", yesterday)
    rows = db.query(
        "SELECT * FROM metrics_daily WHERE workspace_id='demo' AND date=?", (yesterday,)
    )
    gmv = sum((Decimal(row["gmv"]) for row in rows if row["gmv"] is not None), Decimal("0"))
    views = sum(int(row["views"]) for row in rows if row["views"] is not None)
    orders = sum(int(row["orders"] or 0) for row in rows)
    assert Decimal(payload["kpis"]["gmv"]) == gmv
    assert payload["kpis"]["views"] == views
    assert payload["kpis"]["orders"] == orders
    assert payload["kpis"]["row_count"] == len(rows)
    assert payload["metric_row_ids"] == [row["id"] for row in rows]
    assert payload["kpis"]["views_complete"] is False  # 有一行 views 故意缺失


def test_diagnostic_trace_points_back_to_raw_metric_rows():
    report.seed_demo("demo")
    diag = report.diagnostics("demo")
    assert diag["diagnostics"]
    first = diag["diagnostics"][0]
    basis = first["metric_basis"]
    assert basis["metric"] and basis["current"] is not None and basis["baseline"] is not None
    assert basis["source_table"] == "metrics_daily"
    assert basis["source_row_ids"]
    trace = report.trace_diagnostic("demo", diag_id=first["id"])
    assert trace["metric_basis"]["metric"] == basis["metric"]
    rows = trace["rows"]
    assert rows
    roles = {row["role"] for row in rows}
    assert "current" in roles and "baseline" in roles
    assert all(row["source"] == "sandbox_seed" for row in rows)


def test_every_top3_action_has_metric_basis():
    report.seed_demo("demo")
    payload = report.get_report("demo")
    assert len(payload["today_top3"]) == 3
    for action in payload["today_top3"]:
        basis = action["metric_basis"]
        assert basis["metric"]
        assert "source_table" in basis and "source_row_ids" in basis


def test_gmv_max_is_labeled_and_not_counted_in_revenue():
    report.seed_demo("demo")
    payload = report.get_report("demo")
    assert payload["gmv_max"]["label"] == "GMV Max 归因含自然单，非纯付费 ROAS"
    assert "自然单" in payload["gmv_max"]["note"]
    assert payload["gmv_max"]["counted_in_revenue"] is False
    assert payload["gmv_max"]["ad_gmv"] != payload["kpis"]["gmv"]


def test_missing_metrics_stay_empty_not_estimated():
    report.seed_demo("demo")
    missing_day = (date.today() - timedelta(days=30)).isoformat()
    sync = report.sync_metrics("demo", missing_day)
    assert sync["status"] == "missing"
    assert sync["data_gap"] is True
    payload = report.get_report("demo", missing_day)
    assert payload["no_data"] is True
    assert payload["kpis"] is None
    assert any(gap["kind"] == "metrics_absent" for gap in payload["data_gaps"])
    assert payload["today_top3"][0]["metric_basis"]["current"] == "0 行"
