"""B5B 经营洞察规则内核（R-01~R-13，同口径基线 + 七条异常）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

METRICS = ("gmv", "orders", "visitors", "ad_spend", "ad_gmv")
KEY_METRICS = ("gmv", "orders", "visitors", "ad_spend")
RULE_CODES = (
    "gmv_drop",
    "refund_high",
    "spend_no_orders",
    "views_drop",
    "metric_missing",
    "gmv_spike",
    "no_data",
)
LEVELS = ("high", "medium", "low")
LEVEL_RANK = {"high": 0, "medium": 1, "low": 2}
WINDOW_DAYS = 7
REFUND_RATE_THRESHOLD = Decimal("0.05")
GMV_DROP_THRESHOLD = Decimal("-20")
VIEWS_DROP_THRESHOLD = Decimal("-30")
SPIKE_THRESHOLD = Decimal("50")
SPEND_UP_THRESHOLD = Decimal("50")
ORDERS_UP_THRESHOLD = Decimal("5")

RULE_TITLES = {
    "gmv_drop": "GMV 环比下滑",
    "refund_high": "退款率偏高",
    "spend_no_orders": "花了钱没出单",
    "views_drop": "曝光下滑",
    "metric_missing": "指标缺失",
    "gmv_spike": "GMV 异常上涨",
    "no_data": "无数据",
}
RULE_LEVELS = {
    "gmv_drop": "high",
    "refund_high": "high",
    "spend_no_orders": "high",
    "views_drop": "medium",
    "metric_missing": "medium",
    "gmv_spike": "low",
    "no_data": "high",
}
RULE_ADVICE = {
    "gmv_drop": "查下滑商品的转化链路：先看浏览→订单，再查库存与价格",
    "refund_high": "按商品抽查退款原因与批次，先把退款率压到 5% 以下",
    "spend_no_orders": "暂停花费涨但订单不涨的广告组，只留出单素材",
    "views_drop": "看曝光下滑的素材与投放，确认是否停投或改素材",
    "metric_missing": "补齐缺失指标后重算日报；缺值不补 0",
    "gmv_spike": "核对上涨是否口径变化或重复计入，别急着放量",
    "no_data": "确认平台导出是否漏了 T-1 数据，再重算",
}
RULE_OWNER = {
    "gmv_drop": "运营",
    "refund_high": "客服",
    "spend_no_orders": "投放",
    "views_drop": "投放",
    "metric_missing": "运营",
    "gmv_spike": "运营",
    "no_data": "运营",
}


class InsightError(ValueError):
    pass


def t_minus_one(today: date) -> date:
    return today - timedelta(days=1)


def reject_today(report_date: date, today: date) -> None:
    if report_date >= today:
        raise InsightError("日报固定 T-1：当天数据不进日报，请求当天直接拒绝")


def _num(value) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _row_has_value(row: Mapping) -> bool:
    return any(_num(row.get(metric)) is not None for metric in METRICS)


def baseline(rows: Sequence[Mapping], report_date: date) -> dict:
    """R-03/R-04：只在 T-1 有值的同一批商品上算；分母是真正有值的天数。"""
    t1_rows = [row for row in rows if row["stat_date"] == report_date and _row_has_value(row)]
    products = sorted({row["product_id"] for row in t1_rows})
    start = report_date - timedelta(days=WINDOW_DAYS)
    window = [
        row
        for row in rows
        if row["product_id"] in products and start <= row["stat_date"] < report_date
    ]
    metrics: dict[str, dict] = {}
    for metric in METRICS:
        current_values = [
            _num(row.get(metric))
            for row in t1_rows
            if _num(row.get(metric)) is not None
        ]
        current = sum(current_values) if current_values else None
        per_day: dict[date, Decimal] = {}
        for row in window:
            value = _num(row.get(metric))
            if value is None:
                continue
            per_day[row["stat_date"]] = per_day.get(row["stat_date"], Decimal("0")) + value
        days = len(per_day)
        base = (sum(per_day.values()) / Decimal(days)) if days else None
        delta_pct = None
        if current is not None and base is not None and base != 0:
            delta_pct = ((current - base) / base * Decimal("100")).quantize(Decimal("0.01"))
        missing = current is None
        metrics[metric] = {
            "current": None if current is None else str(current.quantize(Decimal("0.01"))),
            "baseline": None if base is None else str(base.quantize(Decimal("0.01"))),
            "delta_pct": None if delta_pct is None else str(delta_pct),
            "days": days,
            "missing": missing,
        }
    return {
        "window_days": WINDOW_DAYS,
        "product_count": len(products),
        "products": [str(product) for product in products],
        "metrics": metrics,
        "source_rows": [
            row.get("source_row") for row in t1_rows if row.get("source_row")
        ],
    }


def _pct(meta: Mapping) -> Decimal | None:
    return _num(meta.get("delta_pct"))


def diagnose(
    *,
    baseline_meta: Mapping,
    refund: Decimal | None,
    has_t1_data: bool,
) -> list[dict]:
    """七条异常规则；规则码与级别固定，不临时加。"""
    if not has_t1_data:
        return [
            {
                "rule_code": "no_data",
                "level": RULE_LEVELS["no_data"],
                "metric": None,
                "current_value": None,
                "baseline_value": None,
                "delta": None,
                "source_row": None,
                "advice": RULE_ADVICE["no_data"],
            }
        ]
    metrics = baseline_meta.get("metrics", {})
    source_row = ",".join(baseline_meta.get("source_rows") or []) or None
    found: list[dict] = []

    def add(rule_code: str, metric: str | None, current=None, base=None, delta=None) -> None:
        found.append(
            {
                "rule_code": rule_code,
                "level": RULE_LEVELS[rule_code],
                "metric": metric,
                "current_value": None if current is None else str(current),
                "baseline_value": None if base is None else str(base),
                "delta": None if delta is None else str(delta),
                "source_row": source_row,
                "advice": RULE_ADVICE[rule_code],
            }
        )

    gmv = metrics.get("gmv", {})
    gmv_delta = _pct(gmv)
    if gmv_delta is not None and gmv_delta <= GMV_DROP_THRESHOLD:
        add("gmv_drop", "gmv", gmv.get("current"), gmv.get("baseline"), gmv_delta)

    gmv_current = _num(gmv.get("current"))
    if refund is not None and gmv_current is not None and gmv_current > 0:
        rate = (refund / gmv_current).quantize(Decimal("0.0001"))
        if rate >= REFUND_RATE_THRESHOLD:
            add("refund_high", "refund_rate", str(rate), "0.05", None)

    spend_delta = _pct(metrics.get("ad_spend", {}))
    orders_delta = _pct(metrics.get("orders", {}))
    if (
        spend_delta is not None
        and spend_delta >= SPEND_UP_THRESHOLD
        and orders_delta is not None
        and orders_delta <= ORDERS_UP_THRESHOLD
    ):
        add(
            "spend_no_orders",
            "ad_spend",
            metrics.get("ad_spend", {}).get("current"),
            metrics.get("ad_spend", {}).get("baseline"),
            spend_delta,
        )

    views_delta = _pct(metrics.get("visitors", {}))
    if views_delta is not None and views_delta <= VIEWS_DROP_THRESHOLD:
        add(
            "views_drop",
            "visitors",
            metrics.get("visitors", {}).get("current"),
            metrics.get("visitors", {}).get("baseline"),
            views_delta,
        )

    missing = [metric for metric in KEY_METRICS if metrics.get(metric, {}).get("missing")]
    if missing:
        add(
            "metric_missing",
            ",".join(missing),
            None,
            None,
            None,
        )

    if gmv_delta is not None and gmv_delta >= SPIKE_THRESHOLD:
        add("gmv_spike", "gmv", gmv.get("current"), gmv.get("baseline"), gmv_delta)

    found.sort(key=lambda item: (LEVEL_RANK[item["level"]], RULE_CODES.index(item["rule_code"])))
    return found


def three_things(diagnostics: Sequence[Mapping]) -> list[dict]:
    """R-08：按严重度排序，最多三条；诊断是现象，三件事是动作。"""
    items: list[dict] = []
    for diagnostic in diagnostics:
        if len(items) >= 3:
            break
        if diagnostic["level"] == "low" and len(items) >= 2:
            continue
        items.append(
            {
                "rank": len(items) + 1,
                "action": RULE_ADVICE[diagnostic["rule_code"]],
                "owner": RULE_OWNER[diagnostic["rule_code"]],
                "why": RULE_TITLES[diagnostic["rule_code"]],
                "metric": diagnostic.get("metric"),
                "source_row": diagnostic.get("source_row"),
                "routine": diagnostic["level"] == "low",
            }
        )
    return items
