"""B5B 票 03：同口径基线 + 七条异常规则。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app.domains.insight.domain import rules

REPORT = date(2026, 11, 30)
PRODUCTS = [f"p{i}" for i in range(1, 11)]


def row(product: str, day: date, *, gmv=None, orders=None, visitors=None, ad_spend=None):
    return {
        "product_id": product,
        "stat_date": day,
        "gmv": None if gmv is None else Decimal(gmv),
        "orders": orders,
        "visitors": visitors,
        "ad_spend": None if ad_spend is None else Decimal(ad_spend),
        "ad_gmv": None,
    }


def cohort_rows(*, missing_days: int = 2, drop_products: int = 0) -> list[dict]:
    rows: list[dict] = []
    window = [REPORT - timedelta(days=offset) for offset in range(1, 8)]
    active = PRODUCTS[: 8 - drop_products]
    for index, product in enumerate(active):
        rows.append(row(product, REPORT, gmv="10", orders=2, visitors=100))
        for day_index, day in enumerate(window):
            if day_index < missing_days:
                continue
            rows.append(row(product, day, gmv="10", orders=2, visitors=100))
    # 两个 T-1 全空商品，另有基线数据；必须整批排除，不能抬高基线。
    for product in PRODUCTS[8:10]:
        rows.append(row(product, REPORT))
        for day in window:
            rows.append(row(product, day, gmv="100", orders=10, visitors=1000))
    return rows


def test_same_cohort_and_real_baseline_days() -> None:
    result = rules.baseline(cohort_rows(), REPORT)
    assert result["product_count"] == 8
    assert result["metrics"]["gmv"]["days"] == 5
    assert result["metrics"]["gmv"]["baseline"] == "80.00"
    assert result["metrics"]["gmv"]["current"] == "80.00"
    assert result["metrics"]["gmv"]["delta_pct"] == "0.00"


def test_product_dropped_from_both_sides() -> None:
    result = rules.baseline(cohort_rows(drop_products=1), REPORT)
    assert result["product_count"] == 7
    assert result["metrics"]["gmv"]["current"] == "70.00"
    assert result["metrics"]["gmv"]["baseline"] == "70.00"


def test_missing_value_is_not_zero_and_not_minus_hundred() -> None:
    rows = cohort_rows()
    rows[0]["gmv"] = None
    result = rules.baseline(rows, REPORT)
    assert result["metrics"]["gmv"]["current"] == "70.00"
    assert result["metrics"]["gmv"]["delta_pct"] == "-12.50"


def test_no_baseline_when_no_t1_products() -> None:
    result = rules.baseline([row("p1", REPORT - timedelta(days=1), gmv="5")], REPORT)
    assert result["product_count"] == 0
    assert result["metrics"]["gmv"]["days"] == 0
    assert result["metrics"]["gmv"]["delta_pct"] is None


def meta(**overrides) -> dict:
    metrics = {}
    for metric in rules.METRICS:
        metrics[metric] = {
            "current": "100",
            "baseline": "100",
            "delta_pct": "0",
            "days": 7,
            "missing": False,
        }
    for key, value in overrides.items():
        if key.endswith("_missing"):
            metrics[key[: -len("_missing")]]["missing"] = value
            metrics[key[: -len("_missing")]]["current"] = None
        elif key.endswith("_delta"):
            metrics[key[: -len("_delta")]]["delta_pct"] = value
    return {"metrics": metrics, "products": PRODUCTS[:8], "source_rows": ["md#1"]}


def codes(result):
    return [item["rule_code"] for item in result]


def test_each_of_seven_rules_can_fire() -> None:
    assert "gmv_drop" in codes(
        rules.diagnose(baseline_meta=meta(gmv_delta="-20"), refund=None, has_t1_data=True)
    )
    assert "refund_high" in codes(
        rules.diagnose(
            baseline_meta=meta(), refund=Decimal("60"), has_t1_data=True
        )
    )
    assert "spend_no_orders" in codes(
        rules.diagnose(
            baseline_meta=meta(ad_spend_delta="60", orders_delta="5"),
            refund=None,
            has_t1_data=True,
        )
    )
    assert "views_drop" in codes(
        rules.diagnose(
            baseline_meta=meta(visitors_delta="-30"), refund=None, has_t1_data=True
        )
    )
    assert "metric_missing" in codes(
        rules.diagnose(
            baseline_meta=meta(gmv_missing=True), refund=None, has_t1_data=True
        )
    )
    assert "gmv_spike" in codes(
        rules.diagnose(baseline_meta=meta(gmv_delta="50"), refund=None, has_t1_data=True)
    )
    no_data = rules.diagnose(baseline_meta={}, refund=None, has_t1_data=False)
    assert codes(no_data) == ["no_data"]


def test_rule_levels_are_fixed() -> None:
    diagnostics = rules.diagnose(
        baseline_meta=meta(gmv_delta="-30"),
        refund=Decimal("60"),
        has_t1_data=True,
    )
    levels = {item["rule_code"]: item["level"] for item in diagnostics}
    assert levels["gmv_drop"] == "high"
    assert levels["refund_high"] == "high"
    assert rules.diagnose(
        baseline_meta=meta(visitors_delta="-40"), refund=None, has_t1_data=True
    )[0]["level"] == "medium"


def test_three_things_max_three_and_ordered() -> None:
    diagnostics = rules.diagnose(
        baseline_meta=meta(gmv_delta="-30", ad_spend_delta="60", orders_delta="0"),
        refund=Decimal("60"),
        has_t1_data=True,
    )
    things = rules.three_things(diagnostics)
    assert 1 <= len(things) <= 3
    assert things[0]["action"]
    assert things[0]["source_row"] == "md#1"
    assert [item["rank"] for item in things] == list(range(1, len(things) + 1))


def test_three_things_do_not_pad() -> None:
    assert rules.three_things([]) == []
