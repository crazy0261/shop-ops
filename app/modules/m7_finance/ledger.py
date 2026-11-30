"""W10 资金与算账：万里汇沙箱只读、成本卡、利润表、对账、历史汇率。

硬口径：
- 只读沙箱：inquiryBalance / inquiryAvailableQuota / inquiryStatementList+Detail / inquiryRate；
  不提供任何提现、支付、改密码入口，凭证不入库
- 金额一律 DECIMAL 字符串，不用 float
- 汇率用发生日汇率；缺汇率就报错，禁止用“当前汇率”回算历史
- GMV Max 的 ad_gmv 只是参考（含自然单），绝不进利润表收入
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from config import settings
from core import db, events
from core.errors import AppError, BadRequest, NotFound
from core.workspace import current_workspace

GMV_MAX_LABEL = "GMV Max 归因含自然单，非纯付费 ROAS"
GMV_MAX_NOTE = "ad_gmv 含自然单归因，只能作广告报表参考；利润表收入一律以平台结算金额为准，ad_gmv 不计入收入"

DDL = (
    """
    CREATE TABLE IF NOT EXISTS m7_cost_cards (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        product_id    INTEGER NOT NULL,
        batch_no      TEXT NOT NULL,
        effective_date TEXT NOT NULL,
        list_price_usd TEXT NOT NULL,
        unit_cost_cny TEXT NOT NULL,
        first_leg_cny TEXT NOT NULL,
        packaging_cny TEXT NOT NULL,
        platform_fee_rate TEXT NOT NULL,
        ad_alloc_cny  TEXT NOT NULL,
        return_loss_rate TEXT NOT NULL,
        landed_cost_cny TEXT NOT NULL,
        is_test       INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL,
        UNIQUE(workspace_id, product_id, batch_no)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS m7_fx_rates (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        currency     TEXT NOT NULL,
        rate_date    TEXT NOT NULL,
        rate_to_cny  TEXT NOT NULL,
        source       TEXT NOT NULL DEFAULT 'sandbox_seed',
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL,
        UNIQUE(workspace_id, currency, rate_date)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS m7_settlements (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id    TEXT NOT NULL DEFAULT 'demo',
        store_id        INTEGER,
        statement_no    TEXT NOT NULL,
        settlement_date TEXT NOT NULL,
        gross           TEXT NOT NULL,
        fee             TEXT NOT NULL,
        net             TEXT NOT NULL,
        currency        TEXT NOT NULL DEFAULT 'USD',
        source          TEXT NOT NULL DEFAULT 'sandbox_seed',
        is_test         INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT NOT NULL,
        UNIQUE(workspace_id, statement_no)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS m7_recon_runs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        run_at       TEXT NOT NULL,
        period_from  TEXT NOT NULL,
        period_to    TEXT NOT NULL,
        total        INTEGER NOT NULL,
        matched      INTEGER NOT NULL,
        match_rate   TEXT NOT NULL,
        diff_count   INTEGER NOT NULL,
        result_json  TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_m7_cost_product ON m7_cost_cards(workspace_id, product_id, effective_date)",
    "CREATE INDEX IF NOT EXISTS idx_m7_settle_date ON m7_settlements(workspace_id, settlement_date)",
    "CREATE INDEX IF NOT EXISTS idx_m7_fx_date ON m7_fx_rates(workspace_id, currency, rate_date)",
)


def ensure_schema() -> None:
    conn = db.connect()
    for ddl in DDL:
        conn.execute(ddl)
    conn.commit()


# ---------------------------------------------------------------- 数值与时间

def _money(value: Any) -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise BadRequest(f"金额不是合法 DECIMAL：{value!r}", "用字符串或整数，如 \"12.30\"；不要传 float",
                         code="E_MONEY") from exc


def _rate(value: Any) -> Decimal:
    try:
        decimal = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise BadRequest(f"系数不是合法 DECIMAL：{value!r}", "费率用 0–1 的小数，如 \"0.08\"", code="E_RATE") from exc
    if decimal < 0:
        raise BadRequest("费率不能为负", "检查 platform_fee_rate / return_loss_rate", code="E_RATE")
    return decimal


def _s(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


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


def _period(period: str, anchor: str | None) -> tuple[date, date]:
    anchor_date = _parse_date(anchor)
    if period == "week":
        start = anchor_date - timedelta(days=anchor_date.weekday())
        return start, start + timedelta(days=6)
    if period == "month":
        start = anchor_date.replace(day=1)
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return start, next_month - timedelta(days=1)
    raise BadRequest(f"period 只能是 week 或 month：{period}", "?period=week&anchor=2026-11-23", code="E_PERIOD")


# ---------------------------------------------------------------- 表结构辅助

def _json_load(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 汇率：只用发生日

def get_fx_rate(ws: str, currency: str, day: str) -> Decimal:
    if currency.upper() == "CNY":
        return Decimal("1")
    row = db.query_one(
        "SELECT rate_to_cny FROM m7_fx_rates WHERE workspace_id = ? AND currency = ? AND rate_date = ?",
        (ws, currency.upper(), day),
    )
    if not row:
        raise AppError(
            f"缺少 {day} 的 {currency}→CNY 发生日汇率",
            "先补录该日汇率再重算；禁止用今天的汇率回算历史金额，会把利润算歪",
            code="E_FX_MISSING", http_status=422,
            extra={"currency": currency.upper(), "date": day},
        )
    return Decimal(row["rate_to_cny"])


def convert(ws: str, amount: Any, currency: str, day: str, recorded_rate: str | None = None) -> Decimal:
    """优先级：流水里记录的 fx_rate > 发生日汇率表；绝不使用当前汇率。"""
    if currency.upper() == "CNY":
        return _money(amount)
    if recorded_rate:
        try:
            rate = Decimal(str(recorded_rate))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise BadRequest(f"流水里的 fx_rate 不合法：{recorded_rate}", "修这条流水的汇率，不要用当前汇率替代",
                             code="E_FX_BAD") from exc
    else:
        rate = get_fx_rate(ws, currency, day)
    return _money(Decimal(str(amount)) * rate)


def upsert_fx_rate(ws: str, payload: dict, actor: str = "api") -> dict:
    ensure_schema()
    currency = str(payload.get("currency") or "USD").upper()
    day = _parse_date(payload.get("rate_date")).isoformat()
    rate_value = _rate(payload.get("rate_to_cny"))
    if rate_value <= 0:
        raise BadRequest("汇率必须大于 0", "填 1 USD 兑多少 CNY，如 7.12", code="E_FX_BAD")
    source = str(payload.get("source") or "manual")
    existing = db.query_one(
        "SELECT * FROM m7_fx_rates WHERE workspace_id = ? AND currency = ? AND rate_date = ?",
        (ws, currency, day),
    )
    if existing:
        db.execute(
            "UPDATE m7_fx_rates SET rate_to_cny = ?, source = ?, created_at = ? WHERE id = ?",
            (_s(rate_value), source, _iso(_now()), existing["id"]),
        )
        action = "updated"
    else:
        db.execute(
            "INSERT INTO m7_fx_rates (workspace_id, currency, rate_date, rate_to_cny, source, is_test, created_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)",
            (ws, currency, day, _s(rate_value), source, _iso(_now())),
        )
        action = "created"
    events.emit("finance.fx.upsert", "fx_rate", f"{currency}:{day}",
                {"currency": currency, "date": day, "rate": _s(rate_value), "source": source, "action": action},
                actor=actor, workspace_id=ws)
    return {"currency": currency, "rate_date": day, "rate_to_cny": _s(rate_value), "source": source, "action": action}


# ---------------------------------------------------------------- 成本卡

def _latest_cost_card(ws: str, product_id: int, on_or_before: date) -> dict | None:
    return db.query_one(
        "SELECT * FROM m7_cost_cards WHERE workspace_id = ? AND product_id = ? AND effective_date <= ? "
        "ORDER BY effective_date DESC, id DESC LIMIT 1",
        (ws, int(product_id), on_or_before.isoformat()),
    )


def upsert_cost_card(ws: str, payload: dict, actor: str = "api") -> dict:
    ensure_schema()
    product_id = payload.get("product_id")
    if not product_id:
        raise BadRequest("缺少 product_id", "选 products 表里的商品", code="E_COST_NO_PRODUCT")
    product = db.query_one("SELECT * FROM products WHERE workspace_id = ? AND id = ?", (ws, int(product_id)))
    if not product:
        raise NotFound(f"商品不存在：{product_id}", "先由 G1/G2 产出商品档案", code="E_COST_PRODUCT_NOT_FOUND")
    batch_no = str(payload.get("batch_no") or "").strip()
    if not batch_no:
        raise BadRequest("缺少 batch_no", "按批次建成本卡，如 B2026-11-A；同 SKU 不同批次分开记",
                         code="E_COST_NO_BATCH")
    effective = _parse_date(payload.get("effective_date")).isoformat()
    price = _money(payload.get("list_price_usd"))
    unit_cost = _money(payload.get("unit_cost_cny"))
    first_leg = _money(payload.get("first_leg_cny") or "0")
    packaging = _money(payload.get("packaging_cny") or "0")
    fee_rate = _rate(payload.get("platform_fee_rate") or "0")
    ad_alloc = _money(payload.get("ad_alloc_cny") or "0")
    return_rate = _rate(payload.get("return_loss_rate") or "0")
    landed = _money(unit_cost + first_leg + packaging)
    now = _iso(_now())
    existing = db.query_one(
        "SELECT * FROM m7_cost_cards WHERE workspace_id = ? AND product_id = ? AND batch_no = ?",
        (ws, int(product_id), batch_no),
    )
    if existing:
        db.execute(
            "UPDATE m7_cost_cards SET effective_date = ?, list_price_usd = ?, unit_cost_cny = ?, first_leg_cny = ?, "
            "packaging_cny = ?, platform_fee_rate = ?, ad_alloc_cny = ?, return_loss_rate = ?, landed_cost_cny = ?, "
            "updated_at = ? WHERE id = ?",
            (effective, _s(price), _s(unit_cost), _s(first_leg), _s(packaging), _s(fee_rate), _s(ad_alloc),
             _s(return_rate), _s(landed), now, existing["id"]),
        )
        action = "updated"
    else:
        db.execute(
            "INSERT INTO m7_cost_cards (workspace_id, product_id, batch_no, effective_date, list_price_usd, "
            "unit_cost_cny, first_leg_cny, packaging_cny, platform_fee_rate, ad_alloc_cny, return_loss_rate, "
            "landed_cost_cny, is_test, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (ws, int(product_id), batch_no, effective, _s(price), _s(unit_cost), _s(first_leg), _s(packaging),
             _s(fee_rate), _s(ad_alloc), _s(return_rate), _s(landed), now, now),
        )
        action = "created"
    events.emit("finance.cost.upsert", "cost_card", f"{product_id}:{batch_no}",
                {"product_id": int(product_id), "batch_no": batch_no, "effective_date": effective,
                 "landed_cost_cny": _s(landed), "platform_fee_rate": _s(fee_rate),
                 "return_loss_rate": _s(return_rate), "action": action},
                actor=actor, workspace_id=ws)
    return {
        "product_id": int(product_id), "batch_no": batch_no, "effective_date": effective,
        "list_price_usd": _s(price), "unit_cost_cny": _s(unit_cost), "first_leg_cny": _s(first_leg),
        "packaging_cny": _s(packaging), "landed_cost_cny": _s(landed),
        "platform_fee_rate": _s(fee_rate), "ad_alloc_cny": _s(ad_alloc),
        "return_loss_rate": _s(return_rate), "action": action,
    }


def list_cost_cards(ws: str) -> list[dict]:
    ensure_schema()
    rows = db.query(
        "SELECT c.*, p.title AS product_title FROM m7_cost_cards c "
        "LEFT JOIN products p ON p.id = c.product_id AND p.workspace_id = c.workspace_id "
        "WHERE c.workspace_id = ? ORDER BY c.product_id, c.effective_date DESC", (ws,)
    )
    return rows


# ---------------------------------------------------------------- 利润表

def pnl(ws: str, period: str = "month", anchor: str | None = None) -> dict:
    ensure_schema()
    start, end = _period(period, anchor)
    settlements = db.query(
        "SELECT * FROM m7_settlements WHERE workspace_id = ? AND settlement_date BETWEEN ? AND ? "
        "ORDER BY settlement_date", (ws, start.isoformat(), end.isoformat()),
    )
    entries = db.query(
        "SELECT * FROM finance_entries WHERE workspace_id = ? AND occurred_at >= ? AND occurred_at < ? "
        "ORDER BY occurred_at",
        (ws, f"{start.isoformat()}T00:00:00", f"{(end + timedelta(days=1)).isoformat()}T00:00:00"),
    )
    metrics = db.query(
        "SELECT * FROM metrics_daily WHERE workspace_id = ? AND date BETWEEN ? AND ?",
        (ws, start.isoformat(), end.isoformat()),
    )
    data_gaps: list[dict] = []
    revenue_gross = Decimal("0")
    revenue_cny = Decimal("0")
    fee_cny = Decimal("0")
    revenue_lines: list[dict] = []
    missing_fx: list[dict] = []
    for settlement in settlements:
        day = settlement["settlement_date"]
        gross = Decimal(settlement["gross"])
        fee = Decimal(settlement["fee"])
        entry = db.query_one(
            "SELECT * FROM finance_entries WHERE workspace_id = ? AND ref_type = 'settlement' AND ref_id = ?",
            (ws, settlement["statement_no"]),
        )
        recorded = entry.get("fx_rate") if entry else None
        try:
            converted = convert(ws, gross, settlement["currency"], day, recorded)
            fee_converted = convert(ws, fee, settlement["currency"], day, recorded)
        except AppError as exc:
            missing_fx.append({"statement_no": settlement["statement_no"], "date": day, "code": exc.code,
                               "message": exc.message})
            continue
        revenue_gross += gross
        revenue_cny += converted
        fee_cny += fee_converted
        revenue_lines.append({
            "statement_no": settlement["statement_no"], "date": day,
            "gross": _s(gross), "fee": _s(fee), "net": _s(Decimal(settlement["net"])),
            "fx_rate": _s(Decimal(recorded)) if recorded else _s(get_fx_rate(ws, settlement["currency"], day)),
            "revenue_cny": _s(converted), "fee_cny": _s(fee_converted),
            "source_entry_id": entry["id"] if entry else None,
        })
    if missing_fx:
        raise AppError(
            f"{len(missing_fx)} 笔结算缺发生日汇率，利润表不出数",
            "按差异清单补录对应日期的汇率；禁止用今天的汇率回算历史",
            code="E_FX_MISSING", http_status=422, extra={"missing": missing_fx},
        )

    # 广告花费（只取财务流水里的实际支出）
    ad_entries = [row for row in entries if row.get("ref_type") == "ad" and row.get("direction") == "out"]
    ad_cny = Decimal("0")
    ad_lines = []
    for entry in ad_entries:
        cny = convert(ws, entry["amount"], entry.get("currency") or "USD",
                      _entry_date(entry).isoformat() if _entry_date(entry) else end.isoformat(), entry.get("fx_rate"))
        ad_cny += cny
        ad_lines.append({"entry_id": entry["id"], "date": _entry_date(entry).isoformat() if _entry_date(entry) else "",
                         "amount": entry["amount"], "currency": entry.get("currency"), "cny": _s(cny)})

    # 退款（优先财务流水；没有流水才用 metrics_daily.refunds，并在 gaps 里标来源）
    refund_entries = [row for row in entries if row.get("direction") == "out"
                      and str(row.get("ref_id") or "").startswith("REFUND")]
    refund_cny = Decimal("0")
    refund_lines = []
    for entry in refund_entries:
        cny = convert(ws, entry["amount"], entry.get("currency") or "USD",
                      _entry_date(entry).isoformat() if _entry_date(entry) else end.isoformat(), entry.get("fx_rate"))
        refund_cny += cny
        refund_lines.append({"entry_id": entry["id"], "date": _entry_date(entry).isoformat() if _entry_date(entry) else "",
                             "amount": entry["amount"], "currency": entry.get("currency"), "cny": _s(cny)})

    # COGS：按每个商品区间订单数 × 区间末生效批次的落地成本
    orders_total = 0
    cogs_cny = Decimal("0")
    cogs_lines = []
    for product in db.query("SELECT * FROM products WHERE workspace_id = ? ORDER BY id", (ws,)):
        product_metrics = [m for m in metrics if int(m.get("product_id") or 0) == int(product["id"])]
        if not product_metrics:
            continue
        orders = sum(int(m.get("orders") or 0) for m in product_metrics)
        orders_total += orders
        card = _latest_cost_card(ws, product["id"], end)
        if not card:
            data_gaps.append({
                "kind": "cost_card_missing", "product_id": product["id"], "title": product["title"],
                "message": "该商品区间内没有批次成本卡，COGS 未计入",
            })
            continue
        cogs = _money(Decimal(card["landed_cost_cny"]) * orders)
        cogs_cny += cogs
        cogs_lines.append({
            "product_id": product["id"], "title": product["title"], "orders": orders,
            "batch_no": card["batch_no"], "landed_cost_cny": card["landed_cost_cny"],
            "cost_card_id": card["id"], "cogs_cny": _s(cogs),
        })

    # 退款缺失时用 metrics 的 refunds（逐日按发生日汇率折算，来源明确标注）
    metrics_refund = sum((Decimal(m.get("refunds") or "0") for m in metrics), Decimal("0"))
    refund_source = "finance_entries" if refund_entries else "metrics_daily"
    if not refund_entries and metrics_refund:
        for metric in metrics:
            amount = Decimal(metric.get("refunds") or "0")
            if not amount:
                continue
            refund_cny += convert(ws, amount, "USD", metric["date"])
        data_gaps.append({"kind": "refund_source",
                          "message": "退款暂无财务流水，暂用 metrics_daily.refunds 按发生日汇率折算（已标注来源）"})

    profit = _money(revenue_cny - cogs_cny - fee_cny - ad_cny - refund_cny)
    margin = (profit / revenue_cny * 100) if revenue_cny else Decimal("0")
    gmv = sum((Decimal(m.get("gmv") or "0") for m in metrics), Decimal("0"))
    ad_gmv = sum((Decimal(m.get("ad_gmv") or "0") for m in metrics), Decimal("0"))
    ad_spend_metric = sum((Decimal(m.get("ad_spend") or "0") for m in metrics), Decimal("0"))
    ad_ratio = (ad_gmv / ad_spend_metric) if ad_spend_metric else None
    return {
        "period": period, "from": start.isoformat(), "to": end.isoformat(),
        "currency": "CNY", "display_currency": "CNY",
        "revenue": {
            "gross_usd": _s(revenue_gross), "cny": _s(revenue_cny),
            "lines": revenue_lines,
            "definition": "平台结算单 gross 按发生日汇率折算；与平台 GMV 可能有账期差",
        },
        "cost": {"cogs_cny": _s(cogs_cny), "lines": cogs_lines, "orders": orders_total,
                 "definition": "各 SKU 区间订单数 × 区间末生效批次落地成本"},
        "platform_fee_cny": _s(fee_cny),
        "ad_spend_cny": _s(ad_cny), "ad_lines": ad_lines,
        "refund_cny": _s(refund_cny), "refund_lines": refund_lines, "refund_source": refund_source,
        "profit_cny": _s(profit), "margin_pct": _s(margin),
        "metrics": {"gmv": _s(gmv), "ad_gmv_attributed": _s(ad_gmv),
                    "ad_spend": _s(ad_spend_metric),
                    "ad_roas_attributed": _s(ad_ratio) if ad_ratio is not None else None},
        "gmv_max": {
            "label": GMV_MAX_LABEL,
            "note": GMV_MAX_NOTE,
            "ad_gmv_attributed": _s(ad_gmv),
            "ad_spend": _s(ad_spend_metric),
            "attributed_ratio": _s(ad_ratio) if ad_ratio is not None else None,
            "counted_in_revenue": False,
        },
        "formula": "利润 = 结算收入(CNY) - 落地成本 - 平台费 - 广告花费 - 退款；结算收入来自平台结算单，不含 ad_gmv",
        "data_gaps": data_gaps,
    }


def _entry_date(entry: dict) -> date | None:
    try:
        return date.fromisoformat(str(entry.get("occurred_at") or "")[:10])
    except ValueError:
        return None


def list_entries(ws: str, limit: int = 100) -> list[dict]:
    ensure_schema()
    return db.query(
        "SELECT id, account_id, direction, amount, currency, fx_rate, fee, ref_type, ref_id, occurred_at, is_test "
        "FROM finance_entries WHERE workspace_id = ? ORDER BY occurred_at DESC, id DESC LIMIT ?",
        (ws, int(limit)),
    )


# ---------------------------------------------------------------- 对账

def reconciliation(ws: str, days: int = 30, persist: bool = True, actor: str = "api") -> dict:
    ensure_schema()
    end = _today()
    start = end - timedelta(days=max(1, min(int(days), 180)) - 1)
    settlements = db.query(
        "SELECT * FROM m7_settlements WHERE workspace_id = ? AND settlement_date BETWEEN ? AND ? "
        "ORDER BY settlement_date, statement_no", (ws, start.isoformat(), end.isoformat()),
    )
    entries = db.query(
        "SELECT * FROM finance_entries WHERE workspace_id = ? AND ref_type = 'settlement' "
        "AND occurred_at >= ? AND occurred_at < ? ORDER BY occurred_at",
        (ws, f"{start.isoformat()}T00:00:00", f"{(end + timedelta(days=1)).isoformat()}T00:00:00"),
    )
    entry_map = {str(row.get("ref_id")): row for row in entries}
    rows = []
    differences = []
    matched = 0
    for settlement in settlements:
        entry = entry_map.get(settlement["statement_no"])
        settlement_date = date.fromisoformat(settlement["settlement_date"])
        base = {
            "statement_no": settlement["statement_no"],
            "settlement_date": settlement["settlement_date"],
            "gross": settlement["gross"], "fee": settlement["fee"], "net": settlement["net"],
            "currency": settlement["currency"],
            "entry_id": entry["id"] if entry else None,
            "entry_amount": entry["amount"] if entry else None,
            "entry_fee": entry["fee"] if entry else None,
            "entry_date": (entry.get("occurred_at") or "")[:10] if entry else None,
        }
        if not entry:
            rows.append({**base, "match": "missing_in_ledger", "match_label": "万里汇无入账"})
            differences.append({
                "kind": "missing_in_ledger", "statement_no": settlement["statement_no"],
                "amount": settlement["net"], "date": settlement["settlement_date"], "fee_diff": None,
                "reason": "平台已结算，万里汇沙箱没有对应入账流水",
                "advice": "补录万里汇入账，或让平台重发结算单；不要直接改平台金额",
            })
            continue
        amount_equal = Decimal(entry["amount"]) == Decimal(settlement["net"])
        entry_date = _entry_date(entry)
        day_gap = abs((entry_date - settlement_date).days) if entry_date else 999
        fee_diff = Decimal(entry["fee"] or "0") - Decimal(settlement["fee"])
        if not amount_equal:
            rows.append({**base, "match": "amount_mismatch", "match_label": "金额不一致"})
            differences.append({
                "kind": "amount_mismatch", "statement_no": settlement["statement_no"],
                "amount": _s(Decimal(entry["amount"]) - Decimal(settlement["net"])) ,
                "date": settlement["settlement_date"],
                "fee_diff": _s(fee_diff),
                "reason": f"平台净额 {settlement['net']}，万里汇入账 {entry['amount']}，差 {_s(Decimal(entry['amount']) - Decimal(settlement['net']))}",
                "advice": "查是否少入账/多扣费/跨月合并；按原始流水核对后再调账",
            })
            continue
        if day_gap > 1:
            rows.append({**base, "match": "date_mismatch", "match_label": "日期差 >1 天"})
            differences.append({
                "kind": "date_mismatch", "statement_no": settlement["statement_no"],
                "amount": settlement["net"], "date": settlement["settlement_date"],
                "fee_diff": _s(fee_diff),
                "reason": f"平台结算 {settlement['settlement_date']}，入账 {entry_date.isoformat()}，差 {day_gap} 天",
                "advice": "查银行到账延迟；超过 3 天联系万里汇客服，不要自行改日期",
            })
            continue
        matched += 1
        rows.append({**base, "match": "matched" if fee_diff == 0 else "matched_fee_diff",
                     "match_label": "匹配" if fee_diff == 0 else "匹配（手续费有差）"})
        if fee_diff != 0:
            differences.append({
                "kind": "fee_diff", "statement_no": settlement["statement_no"],
                "amount": settlement["net"], "date": settlement["settlement_date"],
                "fee_diff": _s(fee_diff),
                "reason": f"平台手续费 {settlement['fee']}，入账手续费 {entry['fee']}，差 {_s(fee_diff)}",
                "advice": "核对费率/汇损/中间行扣费；金额一致时按手续费差异调账，不要重复认收入",
            })
    total = len(settlements)
    rate = (Decimal(matched) / Decimal(total)) if total else Decimal("0")
    result = {
        "from": start.isoformat(), "to": end.isoformat(), "total": total, "matched": matched,
        "match_rate": f"{_s(rate * 100)}%", "match_rate_value": _s(rate),
        "passed": rate >= Decimal("0.95"),
        "threshold": "95%",
        "difference_count": len(differences),
        "rows": rows, "differences": differences,
        "note": "匹配口径：金额一致且日期差 ≤1 天；手续费差异单独列，不影响匹配数",
    }
    if persist:
        db.execute(
            "INSERT INTO m7_recon_runs (workspace_id, run_at, period_from, period_to, total, matched, "
            "match_rate, diff_count, result_json, is_test) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            (ws, _iso(_now()), start.isoformat(), end.isoformat(), total, matched,
             f"{_s(rate * 100)}%", len(differences), json.dumps(result, ensure_ascii=False, default=str)),
        )
        events.emit("finance.recon.run", "reconciliation", f"{start}~{end}",
                    {"total": total, "matched": matched, "match_rate": f"{_s(rate * 100)}%",
                     "diff_count": len(differences), "passed": result["passed"]},
                    actor=actor, workspace_id=ws)
    return result


def latest_recon(ws: str) -> dict | None:
    ensure_schema()
    row = db.query_one(
        "SELECT * FROM m7_recon_runs WHERE workspace_id = ? ORDER BY id DESC LIMIT 1", (ws,)
    )
    if not row:
        return None
    return {**row, "result": _json_load(row.get("result_json"), {})}


# ---------------------------------------------------------------- 万里汇沙箱（只读）

class WorldFirstSandbox:
    """只读沙箱适配器。没有提现/支付/改密码方法，这是设计上的硬边界。"""

    mode = "sandbox"

    def __init__(self, ws: str, account_id: int | None = None):
        self.ws = ws
        self.account_id = account_id

    def inquiryBalance(self) -> dict:
        rows = db.query("SELECT direction, amount, currency FROM finance_entries WHERE workspace_id = ?", (self.ws,))
        balances: dict[str, Decimal] = {}
        for row in rows:
            currency = row.get("currency") or "USD"
            amount = Decimal(row["amount"])
            balances[currency] = balances.get(currency, Decimal("0")) + (amount if row["direction"] == "in" else -amount)
        return {
            "mode": self.mode,
            "balances": [{"currency": code, "amount": _s(value)} for code, value in sorted(balances.items())],
            "note": "沙箱余额由演示流水推导，不是真实资金；不含提现/支付能力",
        }

    def inquiryAvailableQuota(self) -> dict:
        return {
            "mode": self.mode,
            "currency": "USD",
            "available_quota": "5000.00",
            "note": "沙箱演示额度，不可用于真实提现或支付",
        }

    def inquiryStatementList(self, limit: int = 30) -> dict:
        rows = db.query(
            "SELECT statement_no, settlement_date, gross, fee, net, currency FROM m7_settlements "
            "WHERE workspace_id = ? ORDER BY settlement_date DESC LIMIT ?", (self.ws, int(limit)),
        )
        return {"mode": self.mode, "statements": rows, "count": len(rows)}

    def inquiryStatementDetail(self, statement_no: str) -> dict:
        row = db.query_one(
            "SELECT * FROM m7_settlements WHERE workspace_id = ? AND statement_no = ?", (self.ws, statement_no)
        )
        if not row:
            raise NotFound(f"沙箱结算单不存在：{statement_no}", "刷新结算单列表确认编号",
                           code="E_WF_STATEMENT_NOT_FOUND")
        entry = db.query_one(
            "SELECT id, amount, fee, occurred_at FROM finance_entries WHERE workspace_id = ? AND ref_type = 'settlement' AND ref_id = ?",
            (self.ws, statement_no),
        )
        return {"mode": self.mode, "statement": row, "ledger_entry": entry}

    def inquiryRate(self, currency: str = "USD") -> dict:
        row = db.query_one(
            "SELECT rate_date, rate_to_cny, source FROM m7_fx_rates WHERE workspace_id = ? AND currency = ? "
            "ORDER BY rate_date DESC LIMIT 1", (self.ws, currency.upper()),
        )
        if not row:
            return {"mode": self.mode, "currency": currency.upper(), "rate": None,
                    "note": "数据缺失：还没有该币种的发生日汇率，不估算"}
        return {"mode": self.mode, "currency": currency.upper(), **row}

    def forbidden_operations(self) -> list[str]:
        return ["withdraw", "payout", "pay", "transfer", "change_password", "bind_card"]


def sandbox_account(ws: str, method: str, **kwargs) -> dict:
    adapter = WorldFirstSandbox(ws)
    handlers = {
        "balance": adapter.inquiryBalance,
        "available_quota": adapter.inquiryAvailableQuota,
        "statement_list": adapter.inquiryStatementList,
        "inquiry_rate": adapter.inquiryRate,
    }
    if method == "statement_detail":
        return adapter.inquiryStatementDetail(str(kwargs.get("statement_no") or ""))
    handler = handlers.get(method)
    if not handler:
        raise BadRequest(
            f"沙箱只读方法不存在：{method}",
            "只支持 balance / available_quota / statement_list / statement_detail / inquiry_rate；提现与支付一律不碰",
            code="E_WF_METHOD",
        )
    return handler(**kwargs) if kwargs else handler()


# ---------------------------------------------------------------- 种子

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


def _ensure_account(ws: str) -> dict:
    row = db.query_one(
        "SELECT * FROM finance_accounts WHERE workspace_id = ? AND provider = 'worldfirst' ORDER BY id LIMIT 1",
        (ws,),
    )
    if not row:
        db.execute(
            "INSERT INTO finance_accounts (workspace_id, provider, currency, balance, updated_at) "
            "VALUES (?, 'worldfirst', 'USD', '0.00', ?)", (ws, _iso(_now())),
        )
        row = db.query_one(
            "SELECT * FROM finance_accounts WHERE workspace_id = ? AND provider = 'worldfirst' ORDER BY id LIMIT 1",
            (ws,),
        )
    return row


def seed_demo(ws: str, actor: str = "api") -> dict:
    ensure_schema()
    products = _ensure_products(ws)
    account = _ensure_account(ws)
    end = _today()
    created_settlements = 0
    created_entries = 0
    created_rates = 0
    # 30 天演示汇率（沙箱，不是真实行情）
    for offset in range(30):
        day = end - timedelta(days=offset)
        row = db.query_one(
            "SELECT id FROM m7_fx_rates WHERE workspace_id = ? AND currency = 'USD' AND rate_date = ?",
            (ws, day.isoformat()),
        )
        if not row:
            value = Decimal("7.10") + Decimal(offset % 5) * Decimal("0.01")
            db.execute(
                "INSERT INTO m7_fx_rates (workspace_id, currency, rate_date, rate_to_cny, source, is_test, created_at) "
                "VALUES (?, 'USD', ?, ?, 'sandbox_seed', 1, ?)",
                (ws, day.isoformat(), _s(value), _iso(_now())),
            )
            created_rates += 1
    # 30 笔平台结算单（沙箱）
    for index in range(30):
        day = end - timedelta(days=29 - index)
        statement_no = f"WF-DEMO-{day.strftime('%Y%m%d')}-{index + 1:02d}"
        existing = db.query_one(
            "SELECT id FROM m7_settlements WHERE workspace_id = ? AND statement_no = ?", (ws, statement_no)
        )
        if existing:
            continue
        gross = Decimal("100.00") + Decimal(index) * Decimal("10.00")
        fee = _money(gross * Decimal("0.08"))
        net = _money(gross - fee)
        db.execute(
            "INSERT INTO m7_settlements (workspace_id, store_id, statement_no, settlement_date, gross, fee, net, "
            "currency, source, is_test, created_at) VALUES (?, NULL, ?, ?, ?, ?, ?, 'USD', 'sandbox_seed', 1, ?)",
            (ws, statement_no, day.isoformat(), _s(gross), _s(fee), _s(net), _iso(_now())),
        )
        created_settlements += 1
        if index == 12:
            continue  # 故意留一笔万里汇没入账：对账差异
        rate_row = db.query_one(
            "SELECT rate_to_cny FROM m7_fx_rates WHERE workspace_id = ? AND currency = 'USD' AND rate_date = ?",
            (ws, day.isoformat()),
        )
        entry_fee = fee + Decimal("1.20") if index == 7 else fee
        db.execute(
            "INSERT INTO finance_entries (workspace_id, account_id, direction, amount, currency, fx_rate, fee, "
            "ref_type, ref_id, occurred_at, is_test) VALUES (?, ?, 'in', ?, 'USD', ?, ?, 'settlement', ?, ?, 1)",
            (ws, account["id"], _s(net), rate_row["rate_to_cny"] if rate_row else None, _s(entry_fee),
             statement_no, f"{day.isoformat()}T10:00:00+08:00"),
        )
        created_entries += 1
    # 广告支出 6 笔、退款 3 笔（都是沙箱演示）
    for index in range(6):
        day = end - timedelta(days=25 - index * 4)
        ref_id = f"AD-DEMO-{index + 1:02d}"
        if db.query_one("SELECT id FROM finance_entries WHERE workspace_id = ? AND ref_id = ?", (ws, ref_id)):
            continue
        rate = get_fx_rate(ws, "USD", day.isoformat())
        db.execute(
            "INSERT INTO finance_entries (workspace_id, account_id, direction, amount, currency, fx_rate, fee, "
            "ref_type, ref_id, occurred_at, is_test) VALUES (?, ?, 'out', '50.00', 'USD', ?, '0.00', 'ad', ?, ?, 1)",
            (ws, account["id"], _s(rate), ref_id, f"{day.isoformat()}T12:00:00+08:00"),
        )
    for index in range(3):
        day = end - timedelta(days=9 - index * 3)
        ref_id = f"REFUND-DEMO-{index + 1:02d}"
        if db.query_one("SELECT id FROM finance_entries WHERE workspace_id = ? AND ref_id = ?", (ws, ref_id)):
            continue
        rate = get_fx_rate(ws, "USD", day.isoformat())
        db.execute(
            "INSERT INTO finance_entries (workspace_id, account_id, direction, amount, currency, fx_rate, fee, "
            "ref_type, ref_id, occurred_at, is_test) VALUES (?, ?, 'out', '29.99', 'USD', ?, '0.00', 'other', ?, ?, 1)",
            (ws, account["id"], _s(rate), ref_id, f"{day.isoformat()}T14:00:00+08:00"),
        )
    # 成本卡：每个 SKU 两个批次，按生效日期可追溯
    batches = [
        ("B2026-10-A", "2026-10-01", "31.99", "38.50", "6.20", "2.40", "0.08", "4.00", "0.02"),
        ("B2026-11-B", "2026-11-10", "32.99", "39.80", "6.80", "2.60", "0.08", "5.00", "0.03"),
    ]
    for product in products:
        for batch_no, effective, price, unit_cost, first_leg, packaging, fee_rate, ad_alloc, return_rate in batches:
            existing = db.query_one(
                "SELECT id FROM m7_cost_cards WHERE workspace_id = ? AND product_id = ? AND batch_no = ?",
                (ws, product["id"], batch_no),
            )
            if existing:
                continue
            upsert_cost_card(ws, {
                "product_id": product["id"], "batch_no": batch_no, "effective_date": effective,
                "list_price_usd": price, "unit_cost_cny": unit_cost, "first_leg_cny": first_leg,
                "packaging_cny": packaging, "platform_fee_rate": fee_rate,
                "ad_alloc_cny": ad_alloc, "return_loss_rate": return_rate,
            }, actor=actor)
    # 余额字段写回沙箱值，只读展示
    balance = WorldFirstSandbox(ws).inquiryBalance()["balances"]
    usd = next((item["amount"] for item in balance if item["currency"] == "USD"), "0.00")
    db.execute("UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
               (usd, _iso(_now()), account["id"]))
    events.emit("finance.seeded", "workspace", ws,
                {"settlements": created_settlements, "entries": created_entries,
                 "fx_rates": created_rates, "cost_cards": len(products) * 2, "mode": "sandbox", "is_test": 1},
                actor=actor, workspace_id=ws)
    return {
        "workspace_id": ws, "mode": "sandbox", "is_test": 1,
        "settlements": created_settlements, "finance_entries": created_entries,
        "fx_rates": created_rates, "cost_cards": len(products) * 2,
        "account_id": account["id"],
        "note": "全部是 is_test=1 的沙箱演示账；结算与汇率不是真实平台/银行数据",
    }


def status(ws: str) -> dict:
    ensure_schema()
    account = db.query_one(
        "SELECT * FROM finance_accounts WHERE workspace_id = ? AND provider = 'worldfirst' ORDER BY id LIMIT 1", (ws,)
    )
    sandbox = WorldFirstSandbox(ws, account["id"] if account else None)
    counts = {
        "settlements": int((db.query_one("SELECT COUNT(*) AS n FROM m7_settlements WHERE workspace_id = ?", (ws,)) or {}).get("n") or 0),
        "entries": int((db.query_one("SELECT COUNT(*) AS n FROM finance_entries WHERE workspace_id = ?", (ws,)) or {}).get("n") or 0),
        "cost_cards": int((db.query_one("SELECT COUNT(*) AS n FROM m7_cost_cards WHERE workspace_id = ?", (ws,)) or {}).get("n") or 0),
    }
    latest_rate = sandbox.inquiryRate("USD")
    last = latest_recon(ws)
    return {
        "mode": "sandbox", "account": account,
        "balance": sandbox.inquiryBalance(), "available_quota": sandbox.inquiryAvailableQuota(),
        "counts": counts, "fx_latest": latest_rate, "last_recon": last,
        "gmv_max": {"label": GMV_MAX_LABEL, "note": GMV_MAX_NOTE},
        "readonly_methods": ["inquiryBalance", "inquiryAvailableQuota", "inquiryStatementList",
                             "inquiryStatementDetail", "inquiryRate"],
        "forbidden": sandbox.forbidden_operations(),
        "next_step": ("先建沙箱演示账（30 笔结算 + 汇率 + 成本卡）" if counts["settlements"] == 0
                      else "跑对账 30 笔 → 看利润表 → 导出 CSV"),
    }
