"""W11 经营与广告：T-1 指标、日报、可溯源诊断、GMV Max 口径。

硬口径：
- 抓不到就留空并标“数据缺失”，不估算
- 每条建议必须带指标依据：哪个数、对比哪个基线、变化多少、源数据行 id
- GMV Max 归因含自然单，只能标注“非纯付费 ROAS”，不能当广告纯增量
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from config import settings
from core import db, events
from core.errors import BadRequest, NotFound
from core.workspace import current_workspace

GMV_MAX_LABEL = "GMV Max 归因含自然单，非纯付费 ROAS"
GMV_MAX_NOTE = "ad_gmv 含自然单归因；只能作广告报表参考，不能当纯付费 ROAS，也不能当广告纯增量写进利润表"

DDL = (
    """
    CREATE TABLE IF NOT EXISTS m8_reports (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        report_date TEXT NOT NULL,
        payload_json TEXT,
        generated_at TEXT NOT NULL,
        source      TEXT NOT NULL DEFAULT 'metrics_daily',
        no_data     INTEGER NOT NULL DEFAULT 0,
        is_test     INTEGER NOT NULL DEFAULT 1,
        UNIQUE(workspace_id, report_date)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS m8_data_gaps (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        kind        TEXT NOT NULL,
        ref_type    TEXT,
        ref_id      TEXT,
        date        TEXT,
        reason      TEXT NOT NULL,
        created_at  TEXT NOT NULL,
        is_test     INTEGER NOT NULL DEFAULT 1
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_m8_gaps_date ON m8_data_gaps(workspace_id, date)",
    "CREATE INDEX IF NOT EXISTS idx_m8_reports_date ON m8_reports(workspace_id, report_date)",
)


def ensure_schema() -> None:
    conn = db.connect()
    for ddl in DDL:
        conn.execute(ddl)
    conn.commit()


def _now() -> datetime:
    return datetime.now().astimezone()


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _today() -> date:
    return _now().date()


def _parse_date(value: str | None, default: date | None = None) -> date:
    if not value:
        return default or _today()
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise BadRequest(f"日期不是 YYYY-MM-DD：{value}", "如 2026-11-22", code="E_DATE") from exc


def _money(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise BadRequest(f"指标金额不合法：{value!r}", "metrics_daily 金额必须是 DECIMAL 字符串",
                         code="E_METRIC_MONEY") from exc


def _s(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def _pct(current: Decimal | None, baseline: Decimal | None) -> str | None:
    if current is None or baseline is None or baseline == 0:
        return None
    return _s((current - baseline) / baseline * 100)


def _json_load(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 指标

def _ensure_products(ws: str) -> list[dict]:
    specs = [
        ("G4-DEMO-PRODUCT-01", "Demo Storage Bin 01", "Home Storage", "38.50", 620, "30x20x18"),
        ("G4-DEMO-PRODUCT-02", "Demo Cable Organizer 02", "Office", "12.80", 180, "12x8x4"),
        ("G4-DEMO-PRODUCT-03", "Demo Travel Pouch 03", "Travel", "21.60", 250, "24x16x6"),
    ]
    products = []
    for source_ref, title, category, cost, weight, dims in specs:
        row = db.query_one("SELECT * FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, source_ref))
        if not row:
            now = _iso(_now())
            db.execute(
                "INSERT INTO products (workspace_id, source_type, source_ref, title, category_id, cost_cny, "
                "weight_g, dims_json, status, is_test, created_at, updated_at) "
                "VALUES (?, 'manual', ?, ?, ?, ?, ?, ?, 'ready', 1, ?, ?)",
                (ws, source_ref, title, category, cost, weight,
                 json.dumps({"size": dims, "unit": "cm"}, ensure_ascii=False), now, now),
            )
            row = db.query_one("SELECT * FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, source_ref))
        products.append(row)
    return products


PRICE = {
    "G4-DEMO-PRODUCT-01": Decimal("32.99"),
    "G4-DEMO-PRODUCT-02": Decimal("28.50"),
    "G4-DEMO-PRODUCT-03": Decimal("24.99"),
}


def _gap(ws: str, kind: str, date_str: str | None, reason: str, ref_type: str | None = None,
         ref_id: Any = None) -> None:
    ref = None if ref_id is None else str(ref_id)
    existing = db.query_one(
        "SELECT id FROM m8_data_gaps WHERE workspace_id = ? AND kind = ? AND date = ? AND ref_id = ?",
        (ws, kind, date_str, ref),
    )
    if existing:
        return
    db.execute(
        "INSERT INTO m8_data_gaps (workspace_id, kind, ref_type, ref_id, date, reason, created_at, is_test) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
        (ws, kind, ref_type, ref, date_str, reason, _iso(_now())),
    )


def seed_demo(ws: str | None = None, actor: str = "api") -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    products = _ensure_products(ws)
    inserted = 0
    for offset in range(1, 8):
        day = _today() - timedelta(days=offset)
        for index, product in enumerate(products):
            existing = db.query_one(
                "SELECT id FROM metrics_daily WHERE workspace_id = ? AND product_id = ? AND date = ?",
                (ws, product["id"], day.isoformat()),
            )
            if existing:
                continue
            price = PRICE.get(product["source_ref"], Decimal("29.99"))
            base_orders = 18 + index * 6 + (offset % 3)
            orders = base_orders
            gmv = _money(price * orders)
            # 昨天制造两个异常：01/02 商品 GMV 掉到 45%；03 商品 views 缺失
            if offset == 1 and index in (0, 1):
                gmv = _money(gmv * Decimal("0.45"))
            views: int | None = 1200 + index * 180 + (7 - offset) * 40
            if offset == 1 and index == 2:
                views = None  # 抓不到，留空，不估算
            ad_spend = Decimal("80.00")
            ad_gmv = _money(gmv * Decimal("0.55"))
            refunds = _money(price) if (index == 0 and offset == 2) else Decimal("0.00")
            db.execute(
                "INSERT INTO metrics_daily (workspace_id, store_id, product_id, date, views, orders, gmv, "
                "ad_spend, ad_gmv, refunds, source, fetched_at) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ws, product["id"], day.isoformat(), views, orders, _s(gmv), _s(ad_spend), _s(ad_gmv),
                 _s(refunds), "sandbox_seed", _iso(_now())),
            )
            inserted += 1
            if views is None:
                _gap(ws, "metric_missing", day.isoformat(), "沙箱源未返回 views，按缺失处理，不估算",
                     "metrics_daily", f"{product['id']}:views")
    events.emit("insight.seeded", "workspace", ws,
                {"metrics_rows": inserted, "products": len(products), "days": 7,
                 "mode": "sandbox", "is_test": 1},
                actor=actor, workspace_id=ws)
    ensure_reports(ws, 3, actor=actor)
    return {
        "workspace_id": ws, "mode": "sandbox", "is_test": 1,
        "products": len(products), "metrics_rows": inserted, "days": 7,
        "note": "全部是 is_test=1 的沙箱演示指标；views 缺失行已标数据缺失",
    }


def sync_metrics(ws: str | None = None, day: str | None = None, actor: str = "api") -> dict:
    """T-1 回流。沙箱只认已显式种下的行；没有就报缺失，绝不估算。"""
    ensure_schema()
    ws = ws or current_workspace()
    target = _parse_date(day, _today() - timedelta(days=1))
    rows = db.query(
        "SELECT * FROM metrics_daily WHERE workspace_id = ? AND date = ? ORDER BY product_id", (ws, target.isoformat())
    )
    if rows:
        return {"date": target.isoformat(), "rows": len(rows), "status": "ok", "source": rows[0].get("source"),
                "note": "沙箱回流：只搬运已有指标，不做任何估算"}
    _gap(ws, "metrics_absent", target.isoformat(), "目标日期没有任何指标行，标记数据缺失，不估算", "metrics_daily", target)
    events.emit("insight.metrics_sync", "metrics_daily", target.isoformat(),
                {"date": target.isoformat(), "rows": 0, "status": "missing"}, actor=actor, workspace_id=ws)
    return {"date": target.isoformat(), "rows": 0, "status": "missing", "data_gap": True,
            "note": "抓不到就留空；请在数据源恢复后重跑，不要用估算值补"}


def list_metrics(ws: str | None = None, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
    ensure_schema()
    ws = ws or current_workspace()
    start = _parse_date(date_from, _today() - timedelta(days=7))
    end = _parse_date(date_to, _today())
    rows = db.query(
        "SELECT m.*, p.title AS product_title, p.source_ref FROM metrics_daily m "
        "LEFT JOIN products p ON p.id = m.product_id AND p.workspace_id = m.workspace_id "
        "WHERE m.workspace_id = ? AND m.date BETWEEN ? AND ? ORDER BY m.date DESC, m.product_id",
        (ws, start.isoformat(), end.isoformat()),
    )
    return rows


def _gaps(ws: str, day: str) -> list[dict]:
    rows = db.query(
        "SELECT id, kind, ref_type, ref_id, date, reason FROM m8_data_gaps WHERE workspace_id = ? AND date = ?",
        (ws, day),
    )
    return rows


# ---------------------------------------------------------------- 日报

def _sum_rows(rows: list[dict], key: str) -> tuple[Decimal, bool]:
    values = [row.get(key) for row in rows if row.get(key) is not None]
    if not values:
        return Decimal("0"), False
    return sum(_money(value) for value in values), True


def _totals(rows: list[dict]) -> dict:
    gmv, gmv_ok = _sum_rows(rows, "gmv")
    ad_gmv, ad_gmv_ok = _sum_rows(rows, "ad_gmv")
    ad_spend, ad_spend_ok = _sum_rows(rows, "ad_spend")
    refunds, refunds_ok = _sum_rows(rows, "refunds")
    orders = sum(int(row.get("orders") or 0) for row in rows if row.get("orders") is not None)
    views_values = [int(row["views"]) for row in rows if row.get("views") is not None]
    views = sum(views_values)
    return {
        "gmv": _s(gmv) if gmv_ok else None,
        "orders": orders,
        "views": views if views_values else None,
        "ad_spend": _s(ad_spend) if ad_spend_ok else None,
        "ad_gmv": _s(ad_gmv) if ad_gmv_ok else None,
        "refunds": _s(refunds) if refunds_ok else None,
        "views_complete": len(views_values) == len([r for r in rows if r.get("views") is not None]) == len(rows),
        "row_count": len(rows),
    }


def _metrics_for_day(ws: str, day: str) -> list[dict]:
    return db.query(
        "SELECT m.*, p.title AS product_title, p.source_ref FROM metrics_daily m "
        "LEFT JOIN products p ON p.id = m.product_id AND p.workspace_id = m.workspace_id "
        "WHERE m.workspace_id = ? AND m.date = ? ORDER BY m.product_id", (ws, day),
    )


def _baseline(ws: str, day: date, days: int = 7) -> dict:
    rows: list[dict] = []
    days_with_data = 0
    for offset in range(1, days + 1):
        day_rows = _metrics_for_day(ws, (day - timedelta(days=offset)).isoformat())
        if day_rows:
            days_with_data += 1
            rows.extend(day_rows)
    totals = _totals(rows)
    divisor = Decimal(days_with_data or 1)
    avg = {
        "gmv": _s(Decimal(totals["gmv"]) / divisor) if totals["gmv"] is not None else None,
        "orders": int(Decimal(totals["orders"]) / divisor) if days_with_data else 0,
        "ad_spend": _s(Decimal(totals["ad_spend"]) / divisor) if totals["ad_spend"] is not None else None,
        "ad_gmv": _s(Decimal(totals["ad_gmv"]) / divisor) if totals["ad_gmv"] is not None else None,
        "views": int(Decimal(totals["views"]) / divisor) if totals["views"] is not None else None,
        "refunds": _s(Decimal(totals["refunds"]) / divisor) if totals["refunds"] is not None else None,
    }
    return {"days_with_data": days_with_data, "window_days": days, "rows": rows,
            "row_ids": [row["id"] for row in rows], "avg": avg}


def _basis(metric: str, current: Any, baseline: Any, delta: str | None, window: str,
           row_ids: list[int], baseline_ids: list[int], source: str = "metrics_daily") -> dict:
    return {
        "metric": metric,
        "current": current,
        "baseline": baseline,
        "delta_pct": delta,
        "baseline_window": window,
        "source_table": source,
        "source_row_ids": row_ids,
        "baseline_row_ids": baseline_ids,
    }


def _build_report(ws: str, day: date) -> dict:
    rows = _metrics_for_day(ws, day.isoformat())
    gaps = _gaps(ws, day.isoformat())
    if not rows:
        payload = {
            "date": day.isoformat(), "generated_at": _iso(_now()), "mode": "sandbox",
            "no_data": True, "kpis": None, "compare": None,
            "headline": f"{day.isoformat()} 没有 T-1 指标，无法生成有效日报",
            "anomalies": [{
                "id": f"data_missing:{day.isoformat()}", "code": "data_missing", "severity": "high",
                "title": "T-1 指标缺失", "message": "当天没有任何 metrics_daily 行",
                "metric_basis": _basis("data_completeness", "0 行", "至少 1 个商品 × 1 天", "缺失",
                                       "T-1", [], [], "metrics_daily"),
            }],
            "today_top3": [{
                "rank": 1, "action": "先补采 T-1 指标，再谈诊断", "owner": "数据回流",
                "why": "没有源数据，任何数字都是编的",
                "metric_basis": _basis("data_completeness", "0 行", "至少 1 个商品 × 1 天", "缺失",
                                       "T-1", [], [], "metrics_daily"),
            }],
            "best_sellers": [], "data_gaps": gaps + [{"kind": "metrics_absent", "reason": "当天无指标行"}],
            "gmv_max": {"label": GMV_MAX_LABEL, "note": GMV_MAX_NOTE, "ad_gmv": None, "ad_spend": None,
                        "attributed_ratio": None, "counted_in_revenue": False},
            "metric_row_ids": [],
            "source": "metrics_daily",
        }
        return payload

    totals = _totals(rows)
    baseline = _baseline(ws, day, 7)
    avg = baseline["avg"]
    deltas = {
        "gmv": _pct(Decimal(totals["gmv"]) if totals["gmv"] else None,
                    Decimal(avg["gmv"]) if avg["gmv"] else None),
        "orders": _pct(Decimal(totals["orders"]), Decimal(avg["orders"]) if baseline["days_with_data"] else None),
        "ad_spend": _pct(Decimal(totals["ad_spend"]) if totals["ad_spend"] else None,
                         Decimal(avg["ad_spend"]) if avg["ad_spend"] else None),
        "views": _pct(Decimal(totals["views"]) if totals["views"] is not None else None,
                      Decimal(avg["views"]) if avg["views"] is not None else None),
        "refunds": _pct(Decimal(totals["refunds"]) if totals["refunds"] else None,
                        Decimal(avg["refunds"]) if avg["refunds"] else None),
    }
    compare = {
        "baseline_days": baseline["days_with_data"],
        "window_days": baseline["window_days"],
        "gmv_avg": avg["gmv"], "orders_avg": avg["orders"], "ad_spend_avg": avg["ad_spend"],
        "views_avg": avg["views"], "refunds_avg": avg["refunds"],
        "delta_pct": deltas,
        "baseline_row_ids": baseline["row_ids"],
    }
    anomalies: list[dict] = []
    top3: list[dict] = []
    row_ids = [row["id"] for row in rows]

    def add(code: str, severity: str, title: str, message: str, metric: str, current: Any, base: Any,
            delta: str | None) -> None:
        anomaly_id = f"{code}:{day.isoformat()}"
        basis = _basis(metric, current, base, delta, "前7日", row_ids, baseline["row_ids"])
        anomalies.append({"id": anomaly_id, "code": code, "severity": severity,
                          "title": title, "message": message, "metric_basis": basis})

    if deltas["gmv"] is not None and Decimal(deltas["gmv"]) <= Decimal("-20"):
        add("gmv_drop", "high", "GMV 环比明显下滑",
            f"T-1 GMV {totals['gmv']}，较前 7 日均值 {avg['gmv']} 变化 {deltas['gmv']}%",
            "gmv", totals["gmv"], avg["gmv"], deltas["gmv"])
    refund_rate = (Decimal(totals["refunds"]) / Decimal(totals["gmv"]) * 100) if totals["gmv"] and totals["refunds"] else None
    if refund_rate is not None and refund_rate >= Decimal("5"):
        add("refund_high", "high", "退款率偏高",
            f"T-1 退款 {totals['refunds']} / GMV {totals['gmv']} = {_s(refund_rate)}%",
            "refunds", totals["refunds"], avg["refunds"], deltas["refunds"])
    if (deltas["ad_spend"] is not None and Decimal(deltas["ad_spend"]) >= Decimal("50")
            and deltas["orders"] is not None and Decimal(deltas["orders"]) <= Decimal("5")):
        add("ad_spend_waste", "high", "广告花费涨但订单没涨",
            f"广告花费 {totals['ad_spend']} 变化 {deltas['ad_spend']}%，订单仅 {deltas['orders']}%",
            "ad_spend", totals["ad_spend"], avg["ad_spend"], deltas["ad_spend"])
    if deltas["views"] is not None and Decimal(deltas["views"]) <= Decimal("-30"):
        add("views_drop", "medium", "曝光明显下滑",
            f"views {totals['views']}，较前 7 日均值 {avg['views']} 变化 {deltas['views']}%",
            "views", totals["views"], avg["views"], deltas["views"])
    if not totals["views_complete"] or gaps:
        missing_count = sum(1 for row in rows if row.get("views") is None)
        add("metric_gap", "medium", "指标存在缺失",
            f"T-1 有 {missing_count} 个商品 views 缺失；已有缺口记录 {len(gaps)} 条",
            "views_completeness", f"缺失 {missing_count} 个", "应全部有值", "缺失")
    if deltas["gmv"] is not None and Decimal(deltas["gmv"]) >= Decimal("50"):
        add("gmv_spike", "low", "GMV 异常上涨",
            f"T-1 GMV 变化 {deltas['gmv']}%，先确认不是补单/口径变化",
            "gmv", totals["gmv"], avg["gmv"], deltas["gmv"])

    actions_map = {
        "gmv_drop": ("查下滑商品的转化链路：先看该 SKU 的 views→orders，再查库存与价格",
                     "运营/内容", "把 GMV 拉回前 7 日均值"),
        "refund_high": ("按 SKU 抽查退款原因与批次，先把退款率压到 5% 以下",
                        "客服/品控", "减少退款与差评"),
        "ad_spend_waste": ("暂停花费涨但订单不涨的广告组，只留出单素材",
                           "投放", "把广告花费降到均值附近"),
        "views_drop": ("检查发布节奏与素材变异度，补 2 条不同开场的内容",
                       "内容", "views 回到前 7 日均值"),
        "metric_gap": ("补采缺失字段，宁可留空也不要用估算值填",
                       "数据", "指标完整率 100%"),
        "gmv_spike": ("核对补单/退款/口径变化，确认后再决定是否加预算",
                      "运营", "确认增长真实"),
    }
    for anomaly in sorted(anomalies, key=lambda item: {"high": 0, "medium": 1, "low": 2}.get(item["severity"], 3)):
        action, owner, effect = actions_map.get(anomaly["code"], ("按指标依据排查", "运营", "消除异常"))
        top3.append({
            "rank": len(top3) + 1, "action": action, "owner": owner, "why": anomaly["message"],
            "expected_effect": effect, "anomaly_id": anomaly["id"], "metric_basis": anomaly["metric_basis"],
        })
        if len(top3) >= 3:
            break
    routine = [
        ("把 GMV Max 报表与结算对账分开看", "投放/财务", "避免把含自然单的归因 GMV 当纯付费结果",
         _basis("ad_gmv", totals["ad_gmv"], avg["ad_gmv"], deltas["ad_spend"], "前7日", row_ids,
                baseline["row_ids"])),
        ("维持发布节奏，同账号连续内容保持两处以上差异", "内容", "降低同质化与限流风险",
         _basis("orders", totals["orders"], avg["orders"], deltas["orders"], "前7日", row_ids,
                baseline["row_ids"])),
    ]
    for action, owner, effect, basis in routine:
        if len(top3) >= 3:
            break
        top3.append({"rank": len(top3) + 1, "action": action, "owner": owner,
                     "why": "常规经营动作，按指标基线判断", "expected_effect": effect,
                     "anomaly_id": None, "metric_basis": basis})

    best = []
    for row in rows:
        if row.get("gmv") is None:
            continue
        best.append({"product_id": row["product_id"], "title": row.get("product_title"),
                     "gmv": row["gmv"], "orders": row.get("orders"), "metric_row_id": row["id"]})
    best.sort(key=lambda item: Decimal(item["gmv"]), reverse=True)
    best = best[:3]

    ad_ratio = None
    if totals["ad_gmv"] and totals["ad_spend"] and Decimal(totals["ad_spend"]) != 0:
        ad_ratio = _s(Decimal(totals["ad_gmv"]) / Decimal(totals["ad_spend"]) * 100)

    headline = (f"T-1 GMV {totals['gmv'] or '缺失'}，较前 {baseline['days_with_data']} 日均值 "
                f"{avg['gmv'] or '缺失'}（{deltas['gmv'] or '无法比较'}）")
    payload = {
        "date": day.isoformat(), "generated_at": _iso(_now()), "mode": "sandbox",
        "no_data": False, "headline": headline,
        "kpis": totals, "compare": compare, "anomalies": anomalies, "today_top3": top3,
        "best_sellers": best, "data_gaps": gaps,
        "gmv_max": {"label": GMV_MAX_LABEL, "note": GMV_MAX_NOTE,
                    "ad_gmv": totals["ad_gmv"], "ad_spend": totals["ad_spend"],
                    "attributed_ratio": ad_ratio, "counted_in_revenue": False},
        "metric_row_ids": row_ids,
        "source": "metrics_daily",
        "consistency": {
            "gmv_sum": totals["gmv"], "row_count": len(rows),
            "note": "所有数字来自 metrics_daily 当日行求和；缺值为 null，不做估算",
        },
    }
    return payload


def generate_daily_report(ws: str | None = None, day: str | None = None, actor: str = "api") -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    target = _parse_date(day, _today() - timedelta(days=1))
    payload = _build_report(ws, target)
    existing = db.query_one(
        "SELECT id FROM m8_reports WHERE workspace_id = ? AND report_date = ?", (ws, target.isoformat())
    )
    if existing:
        db.execute(
            "UPDATE m8_reports SET payload_json = ?, generated_at = ?, no_data = ? WHERE id = ?",
            (json.dumps(payload, ensure_ascii=False, default=str), payload["generated_at"],
             1 if payload.get("no_data") else 0, existing["id"]),
        )
    else:
        db.execute(
            "INSERT INTO m8_reports (workspace_id, report_date, payload_json, generated_at, source, no_data, is_test) "
            "VALUES (?, ?, ?, ?, 'metrics_daily', ?, 1)",
            (ws, target.isoformat(), json.dumps(payload, ensure_ascii=False, default=str),
             payload["generated_at"], 1 if payload.get("no_data") else 0),
        )
    events.emit("insight.report.generated", "daily_report", target.isoformat(),
                {"date": target.isoformat(), "no_data": bool(payload.get("no_data")),
                 "gmv": (payload.get("kpis") or {}).get("gmv"),
                 "anomalies": len(payload.get("anomalies") or []),
                 "metric_row_ids": payload.get("metric_row_ids")},
                actor=actor, workspace_id=ws)
    return payload


def ensure_reports(ws: str | None = None, days: int = 3, actor: str = "scheduler") -> list[dict]:
    ensure_schema()
    ws = ws or current_workspace()
    results = []
    for offset in range(1, max(1, min(int(days), 14)) + 1):
        day = (_today() - timedelta(days=offset)).isoformat()
        results.append(generate_daily_report(ws, day, actor=actor))
    return results


def get_report(ws: str | None = None, day: str | None = None) -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    target = _parse_date(day, _today() - timedelta(days=1))
    row = db.query_one(
        "SELECT * FROM m8_reports WHERE workspace_id = ? AND report_date = ?", (ws, target.isoformat())
    )
    if row:
        payload = _json_load(row.get("payload_json"), {})
        if payload:
            return payload
    return generate_daily_report(ws, target.isoformat())


def list_reports(ws: str | None = None, limit: int = 30) -> list[dict]:
    ensure_schema()
    ws = ws or current_workspace()
    rows = db.query(
        "SELECT id, report_date, generated_at, source, no_data FROM m8_reports "
        "WHERE workspace_id = ? ORDER BY report_date DESC LIMIT ?", (ws, int(limit)),
    )
    return rows


# ---------------------------------------------------------------- 诊断与溯源

def diagnostics(ws: str | None = None, day: str | None = None) -> dict:
    report = get_report(ws, day)
    return {
        "date": report["date"], "generated_at": report["generated_at"],
        "diagnostics": [
            {**anomaly, "severity_label": {"high": "高", "medium": "中", "low": "低"}.get(anomaly["severity"], "")}
            for anomaly in report.get("anomalies") or []
        ],
        "today_top3": report.get("today_top3") or [],
        "gmv_max": report.get("gmv_max"),
        "data_gaps": report.get("data_gaps") or [],
        "note": "每条建议都带 metric_basis（当前值/基线/变化/源数据行 id），可点开看原始指标",
    }


def trace_diagnostic(ws: str | None = None, day: str | None = None, diag_id: str | None = None) -> dict:
    ensure_schema()
    if not diag_id:
        raise BadRequest("缺少 id", "从诊断列表取 anomaly id，如 gmv_drop:2026-11-22", code="E_DIAG_ID")
    report = get_report(ws, day)
    anomalies = report.get("anomalies") or []
    anomaly = next((item for item in anomalies if item.get("id") == diag_id), None)
    if not anomaly:
        raise NotFound(f"诊断不存在：{diag_id}", "刷新诊断列表；id 由「指标:日期」组成", code="E_DIAG_NOT_FOUND")
    basis = anomaly.get("metric_basis") or {}
    source_ids = [int(value) for value in basis.get("source_row_ids") or []]
    baseline_ids = [int(value) for value in basis.get("baseline_row_ids") or []]
    all_ids = sorted(set(source_ids + baseline_ids))
    rows = db.query(
        "SELECT m.*, p.title AS product_title FROM metrics_daily m "
        "LEFT JOIN products p ON p.id = m.product_id AND p.workspace_id = m.workspace_id "
        "WHERE m.workspace_id = ? AND m.id IN (" + ",".join(str(i) for i in all_ids) + ") ORDER BY m.date, m.product_id",
        (ws,),
    ) if all_ids else []
    for row in rows:
        row["role"] = "current" if int(row["id"]) in source_ids else "baseline"
    return {
        "diagnostic": anomaly,
        "metric_basis": basis,
        "rows": rows,
        "trace_note": "当前值取 source_row_ids，基线取 baseline_row_ids；都是 metrics_daily 原始行，可直接核对",
    }


def status(ws: str | None = None) -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    today = _today().isoformat()
    yesterday = (_today() - timedelta(days=1)).isoformat()
    counts = {
        "metrics_today": int((db.query_one("SELECT COUNT(*) AS n FROM metrics_daily WHERE workspace_id = ? AND date = ?", (ws, today)) or {}).get("n") or 0),
        "metrics_yesterday": int((db.query_one("SELECT COUNT(*) AS n FROM metrics_daily WHERE workspace_id = ? AND date = ?", (ws, yesterday)) or {}).get("n") or 0),
        "reports": int((db.query_one("SELECT COUNT(*) AS n FROM m8_reports WHERE workspace_id = ?", (ws,)) or {}).get("n") or 0),
        "data_gaps": int((db.query_one("SELECT COUNT(*) AS n FROM m8_data_gaps WHERE workspace_id = ?", (ws,)) or {}).get("n") or 0),
    }
    last = db.query_one(
        "SELECT report_date, generated_at, no_data FROM m8_reports WHERE workspace_id = ? "
        "ORDER BY report_date DESC LIMIT 1", (ws,)
    )
    return {
        "mode": "sandbox", "counts": counts, "last_report": last,
        "gmv_max": {"label": GMV_MAX_LABEL, "note": GMV_MAX_NOTE},
        "daily_at": "09:00",
        "next_step": ("先建 7 天沙箱指标" if counts["metrics_yesterday"] == 0
                      else "看 T-1 日报 → 点诊断的「看源数据」→ 导出 CSV"),
        "data_rule": "抓不到就留空并标缺失，绝不估算",
    }
