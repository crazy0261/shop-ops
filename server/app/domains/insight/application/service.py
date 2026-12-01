"""B5B 经营洞用例：指标导入、同口径基线、七条诊断与 T-1 日报。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

import psycopg

from app.domains.insight.domain import rules
from app.domains.insight.infrastructure import repo


class InsightNotFound(LookupError):
    pass


class InsightBadRequest(ValueError):
    pass


class InsightConflict(RuntimeError):
    pass


CANONICAL = (
    "product_id",
    "sku",
    "stat_date",
    "gmv",
    "orders",
    "ad_gmv",
    "ad_spend",
    "visitors",
    "source_row",
)
METRIC_COLUMNS = ("gmv", "orders", "ad_gmv", "ad_spend", "visitors")


def _uuid(value, field: str, *, required: bool = True) -> uuid.UUID | None:
    if value is None or value == "":
        if required:
            raise InsightBadRequest(f"缺少 {field}")
        return None
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError as exc:
        raise InsightBadRequest(f"{field} 不合法") from exc


def _date(value, field: str) -> date:
    if isinstance(value, date):
        return value
    if not value:
        raise InsightBadRequest(f"缺少 {field}")
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise InsightBadRequest(f"{field} 不是合法日期") from exc


def _decimal(value):
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _int(value):
    number = _decimal(value)
    if number is None:
        return None
    return int(number)


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _store(conn: psycopg.Connection, store_id) -> Mapping:
    store = repo.get_store(conn, _uuid(store_id, "store_id"))
    if store is None:
        raise InsightNotFound("店铺不存在")
    return store


# --------------------------------------------------------------------------
# 指标导入
# --------------------------------------------------------------------------
def import_metrics(conn: psycopg.Connection, *, store_id, body: Mapping) -> dict:
    store = _store(conn, store_id)
    filename = str(body.get("filename") or "metrics.csv")
    mapping_version = str(body.get("mapping_version") or "v1")
    mapping = dict(body.get("mapping") or {})
    rows = list(body.get("rows") or [])
    if not rows:
        raise InsightBadRequest("没有可导入的指标行")
    if mapping:
        if not mapping.get("product_id") and not mapping.get("sku"):
            raise InsightBadRequest("映射必须指定商品列（product_id 或 sku）")
        if not mapping.get("stat_date"):
            raise InsightBadRequest("映射必须指定日期列")
    missing_columns = [key for key in METRIC_COLUMNS if key not in mapping]
    if not mapping:
        # 没给映射时按规范列名读；缺的指标列照样记缺口。
        first = rows[0] if isinstance(rows[0], Mapping) else {}
        missing_columns = [key for key in METRIC_COLUMNS if key not in first]
        mapping = {key: key for key in CANONICAL}

    def value_of(row: Mapping, key: str):
        column = mapping.get(key)
        return None if column is None else row.get(column)

    aggregated: dict[tuple[uuid.UUID, date], dict] = {}
    skipped: list[dict] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            skipped.append({"index": index, "reason": "不是对象"})
            continue
        product_id = value_of(row, "product_id")
        if not product_id:
            sku = value_of(row, "sku")
            found = repo.product_by_sku(conn, store["id"], str(sku)) if sku else None
            product_id = None if found is None else found["product_id"]
        if not product_id:
            skipped.append({"index": index, "reason": "缺商品标识（商品或 SKU）"})
            continue
        try:
            target_product = uuid.UUID(str(product_id))
        except ValueError:
            skipped.append({"index": index, "reason": "商品标识不是 UUID"})
            continue
        try:
            stat_date = _date(value_of(row, "stat_date"), "stat_date")
        except InsightBadRequest:
            skipped.append({"index": index, "reason": "日期不合法"})
            continue
        bucket = aggregated.setdefault(
            (target_product, stat_date),
            {"gmv": None, "orders": None, "ad_gmv": None, "ad_spend": None, "visitors": None, "source": []},
        )
        for metric in METRIC_COLUMNS:
            raw = value_of(row, metric)
            number = _int(raw) if metric in ("orders", "visitors") else _decimal(raw)
            if number is None:
                continue
            bucket[metric] = (bucket[metric] or Decimal("0")) + Decimal(number)
        source = value_of(row, "source_row")
        bucket["source"].append(str(source) if source else f"row#{index}")

    for (product_id, stat_date), bucket in aggregated.items():
        repo.upsert_metric(
            conn,
            store_id=store["id"],
            product_id=product_id,
            stat_date=stat_date,
            gmv=bucket["gmv"],
            orders=None if bucket["orders"] is None else int(bucket["orders"]),
            ad_gmv=bucket["ad_gmv"],
            ad_spend=bucket["ad_spend"],
            visitors=None if bucket["visitors"] is None else int(bucket["visitors"]),
            source_row=",".join(bucket["source"]) or None,
        )
    import_id = repo.insert_import(
        conn,
        store_id=store["id"],
        filename=filename,
        mapping_version=mapping_version,
        rows=len(aggregated),
        missing_columns=missing_columns,
    )
    return {
        "import_id": str(import_id),
        "rows": len(aggregated),
        "skipped": skipped,
        "missing_columns": missing_columns,
        "note": "按（商品, 日）聚合 upsert；重复导入不新增",
    }


def metrics(conn: psycopg.Connection, *, store_id, start=None, end=None) -> dict:
    store = _store(conn, store_id)
    start_date = _date(start, "start") if start else None
    end_date = _date(end, "end") if end else None
    rows = repo.list_metrics(conn, store["id"], start_date, end_date)
    return {
        "items": [
            {
                "product_id": str(row["product_id"]),
                "stat_date": row["stat_date"].isoformat(),
                "gmv": None if row["gmv"] is None else str(row["gmv"]),
                "orders": row["orders"],
                "ad_gmv": None if row["ad_gmv"] is None else str(row["ad_gmv"]),
                "ad_spend": None if row["ad_spend"] is None else str(row["ad_spend"]),
                "visitors": row["visitors"],
                "source_row": row["source_row"],
            }
            for row in rows
        ],
        "total": len(rows),
    }


# --------------------------------------------------------------------------
# 日报生成
# --------------------------------------------------------------------------
def _diagnostic_payload(row: Mapping) -> dict:
    return {
        "id": str(row["id"]),
        "rule_code": row["rule_code"],
        "title": rules.RULE_TITLES.get(row["rule_code"], row["rule_code"]),
        "level": row["level"],
        "metric": row["metric"],
        "current_value": None if row["current_value"] is None else str(row["current_value"]),
        "baseline_value": None if row["baseline_value"] is None else str(row["baseline_value"]),
        "delta": None if row["delta"] is None else str(row["delta"]),
        "source_row": row["source_row"],
        "advice": row["advice"],
    }


def _gap_payload(row: Mapping) -> dict:
    return {"kind": row["kind"], "detail": row["detail"]}


def _product_title(conn: psycopg.Connection, product_id: uuid.UUID) -> str:
    product = repo.get_product(conn, product_id)
    return "未知商品" if product is None else product["title"]


def generate(
    conn: psycopg.Connection, *, store_id, report_date, today: date | None = None
) -> dict:
    store = _store(conn, store_id)
    target = _date(report_date, "report_date")
    moment = today or date.today()
    try:
        rules.reject_today(target, moment)
    except rules.InsightError as exc:
        raise InsightBadRequest(str(exc)) from exc

    start = target - timedelta(days=rules.WINDOW_DAYS)
    rows = repo.list_metrics(conn, store["id"], start, target)
    t1_rows = [row for row in rows if row["stat_date"] == target]
    has_t1 = any(
        any(row[metric] is not None for metric in rules.METRICS) for row in t1_rows
    )
    existing = repo.get_report(conn, store["id"], target)
    status = "recalculated" if existing is not None else "generated"

    if not has_t1:
        report_id, _ = repo.upsert_report(
            conn,
            store_id=store["id"],
            report_date=target,
            status="no_data",
            baseline_meta={},
        )
        repo.delete_diagnostics(conn, report_id)
        diagnostic = rules.diagnose(
            baseline_meta={}, refund=None, has_t1_data=False
        )[0]
        repo.insert_diagnostic(conn, report_id, diagnostic)
        repo.upsert_gap(
            conn,
            store_id=store["id"],
            report_date=target,
            kind="no_data",
            detail="没有 T-1 指标，无法生成有效日报（不估算）",
        )
        return report_detail(conn, store_id=store["id"], report_date=target)

    baseline_meta = rules.baseline(rows, target)
    refund = repo.refund_on(conn, store["id"], target)
    diagnostics = rules.diagnose(
        baseline_meta=baseline_meta, refund=refund, has_t1_data=True
    )
    report_id, _ = repo.upsert_report(
        conn,
        store_id=store["id"],
        report_date=target,
        status=status,
        baseline_meta=baseline_meta,
    )
    repo.delete_diagnostics(conn, report_id)
    for diagnostic in diagnostics:
        repo.insert_diagnostic(conn, report_id, diagnostic)

    missing = [
        metric
        for metric in rules.KEY_METRICS
        if baseline_meta["metrics"].get(metric, {}).get("missing")
    ]
    if missing:
        repo.upsert_gap(
            conn,
            store_id=store["id"],
            report_date=target,
            kind="metric_missing",
            detail="T-1 缺失指标：" + "、".join(missing),
        )
    if baseline_meta["product_count"] == 0 or all(
        baseline_meta["metrics"].get(metric, {}).get("days", 0) == 0
        for metric in rules.METRICS
    ):
        repo.upsert_gap(
            conn,
            store_id=store["id"],
            report_date=target,
            kind="baseline_missing",
            detail="前 7 日没有可用基线，环比显示「无基线」",
        )
    if refund is None:
        repo.upsert_gap(
            conn,
            store_id=store["id"],
            report_date=target,
            kind="refund_missing",
            detail="⑥ 结算单没有当日退款数据，退款率不计算",
        )
    return report_detail(conn, store_id=store["id"], report_date=target)


def report_detail(conn: psycopg.Connection, *, store_id, report_date) -> dict:
    store = _store(conn, store_id)
    target = _date(report_date, "report_date")
    report = repo.get_report(conn, store["id"], target)
    if report is None:
        raise InsightNotFound("日报不存在")
    baseline_meta = report["baseline_meta"] or {}
    diagnostics = [_diagnostic_payload(row) for row in repo.list_diagnostics(conn, report["id"])]
    gaps = [_gap_payload(row) for row in repo.list_gaps(conn, store["id"], target)]
    t1_rows = repo.metrics_on(conn, store["id"], target)
    products = [
        {
            "product_id": str(row["product_id"]),
            "title": _product_title(conn, row["product_id"]),
            "gmv": None if row["gmv"] is None else str(row["gmv"]),
            "orders": row["orders"],
            "visitors": row["visitors"],
            "ad_spend": None if row["ad_spend"] is None else str(row["ad_spend"]),
            "ad_gmv": None if row["ad_gmv"] is None else str(row["ad_gmv"]),
            "source_row": row["source_row"],
        }
        for row in t1_rows
    ]
    window = repo.list_metrics(
        conn, store["id"], target - timedelta(days=6), target
    )
    metric_rows = [
        {
            "product_id": str(row["product_id"]),
            "title": _product_title(conn, row["product_id"]),
            "stat_date": row["stat_date"].isoformat(),
            "gmv": None if row["gmv"] is None else str(row["gmv"]),
            "orders": row["orders"],
            "visitors": row["visitors"],
            "ad_spend": None if row["ad_spend"] is None else str(row["ad_spend"]),
            "ad_gmv": None if row["ad_gmv"] is None else str(row["ad_gmv"]),
        }
        for row in window
    ]
    headline = (
        f"{target.isoformat()} 没有 T-1 指标，无法生成有效日报（no_data，不估算）"
        if report["status"] == "no_data"
        else f"{target.isoformat()} T-1 日报"
    )
    return {
        "id": str(report["id"]),
        "store_id": str(store["id"]),
        "report_date": target.isoformat(),
        "status": report["status"],
        "headline": headline,
        "generated_at": _iso(report["created_at"]),
        "baseline": baseline_meta,
        "kpis": baseline_meta.get("metrics", {}),
        "diagnostics": diagnostics,
        "things": rules.three_things(diagnostics),
        "gaps": gaps,
        "products": products,
        "metrics": metric_rows,
        "note": "归因 GMV 含自然单，只作参考，不计入收入/利润行",
    }


def list_reports(conn: psycopg.Connection, *, store_id, limit: int = 10) -> dict:
    store = _store(conn, store_id)
    rows = repo.list_reports(conn, store["id"], limit)
    return {
        "items": [
            {
                "report_date": row["report_date"].isoformat(),
                "status": row["status"],
                "created_at": _iso(row["created_at"]),
            }
            for row in rows
        ],
        "total": len(rows),
    }


def diagnostic_detail(conn: psycopg.Connection, diagnostic_id) -> dict:
    row = repo.get_diagnostic(conn, _uuid(diagnostic_id, "diagnostic_id"))
    if row is None:
        raise InsightNotFound("诊断不存在")
    store_id = row["store_id"]
    target = row["report_date"]
    baseline_meta = row["baseline_meta"] or {}
    products = [uuid.UUID(item) for item in baseline_meta.get("products", [])]
    current_rows = [
        item
        for item in repo.metrics_on(conn, store_id, target)
        if item["product_id"] in products
    ]
    start = target - timedelta(days=rules.WINDOW_DAYS)
    baseline_rows = [
        item
        for item in repo.list_metrics(conn, store_id, start, target - timedelta(days=1))
        if item["product_id"] in products
    ]

    def serialize(item: Mapping, role: str) -> dict:
        return {
            "role": role,
            "stat_date": item["stat_date"].isoformat(),
            "product_id": str(item["product_id"]),
            "title": _product_title(conn, item["product_id"]),
            "visitors": item["visitors"],
            "orders": item["orders"],
            "gmv": None if item["gmv"] is None else str(item["gmv"]),
            "ad_spend": None if item["ad_spend"] is None else str(item["ad_spend"]),
            "ad_gmv": None if item["ad_gmv"] is None else str(item["ad_gmv"]),
            "source_row": item["source_row"],
        }

    return {
        "diagnostic": _diagnostic_payload(row),
        "current_rows": [serialize(item, "current") for item in current_rows],
        "baseline_rows": [serialize(item, "baseline") for item in baseline_rows],
    }


def gaps(conn: psycopg.Connection, *, store_id, report_date: str | None = None) -> dict:
    store = _store(conn, store_id)
    if report_date:
        rows = repo.list_gaps(conn, store["id"], _date(report_date, "report_date"))
    else:
        rows = []
    return {"items": [_gap_payload(row) for row in rows], "total": len(rows)}


# --------------------------------------------------------------------------
# 启动回填 / 导出
# --------------------------------------------------------------------------
def backfill(conn: psycopg.Connection, *, store_id, today: date | None = None, days: int = 3) -> dict:
    store = _store(conn, store_id)
    moment = today or date.today()
    created: list[str] = []
    skipped: list[str] = []
    for offset in range(1, days + 1):
        target = moment - timedelta(days=offset)
        existing = repo.get_report(conn, store["id"], target)
        if existing is not None:
            skipped.append(target.isoformat())
            continue
        generate(conn, store_id=store["id"], report_date=target, today=moment)
        created.append(target.isoformat())
    return {
        "created": created,
        "skipped": skipped,
        "note": "只回填最近 3 天；超过 3 天不自动补；已有人工重算不覆盖",
    }
