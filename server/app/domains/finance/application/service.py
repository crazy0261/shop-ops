"""B5A 资金用例：成本卡、结算单、对账与利润表（只读，不落利润表）。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime

import psycopg

from app.domains.finance.domain import rules
from app.domains.finance.infrastructure import repo


class FinanceNotFound(LookupError):
    pass


class FinanceBadRequest(ValueError):
    pass


class FinanceConflict(RuntimeError):
    pass


def _uuid(value, field: str, *, required: bool = True) -> uuid.UUID | None:
    if value is None or value == "":
        if required:
            raise FinanceBadRequest(f"缺少 {field}")
        return None
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError as exc:
        raise FinanceBadRequest(f"{field} 不合法") from exc


def _date(value, field: str) -> date:
    if isinstance(value, date):
        return value
    if not value:
        raise FinanceBadRequest(f"缺少 {field}")
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise FinanceBadRequest(f"{field} 不是合法日期") from exc


def _money(value, field: str):
    try:
        return rules.money(value)
    except rules.MoneyError as exc:
        raise FinanceBadRequest(f"{field}：{exc}") from exc


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _store(conn: psycopg.Connection, store_id) -> Mapping:
    store = repo.get_store(conn, _uuid(store_id, "store_id"))
    if store is None:
        raise FinanceNotFound("店铺不存在")
    return store


def _period(period: str | None) -> tuple[str, date, date]:
    if not period:
        today = date.today()
        period = f"{today.year:04d}-{today.month:02d}"
    try:
        start, end = rules.period_bounds(period)
    except ValueError as exc:
        raise FinanceBadRequest(str(exc)) from exc
    return period, start, end


# --------------------------------------------------------------------------
# 成本卡
# --------------------------------------------------------------------------
def _cost_card(row: Mapping) -> dict:
    return {
        "id": str(row["id"]),
        "product_id": str(row["product_id"]),
        "effective_date": row["effective_date"].isoformat(),
        "purchase": rules.as_text(row["purchase"]),
        "first_leg": rules.as_text(row["first_leg"]),
        "packing": rules.as_text(row["packing"]),
        "landed_cost": rules.as_text(row["landed_cost"]),
        "usable": row["landed_cost"] is not None,
        "source": row["source"],
    }


def cost_cards(conn: psycopg.Connection, store_id, product_id=None) -> dict:
    store = _store(conn, store_id)
    rows = repo.list_cost_cards(conn, store["id"], _uuid(product_id, "product_id", required=False))
    return {"items": [_cost_card(row) for row in rows], "total": len(rows)}


def save_cost_card(conn: psycopg.Connection, *, store_id, product_id, body: Mapping) -> dict:
    store = _store(conn, store_id)
    target = _uuid(product_id, "product_id")
    source = str(body.get("source") or "").strip()
    if not source:
        raise FinanceBadRequest("成本卡必须带批次号（source）")
    effective = _date(body.get("effective_date"), "effective_date")
    purchase = _money(body.get("purchase"), "purchase")
    first_leg = _money(body.get("first_leg"), "first_leg")
    packing = _money(body.get("packing"), "packing")
    card_id, created = repo.upsert_cost_card(
        conn,
        store_id=store["id"],
        product_id=target,
        effective_date=effective,
        purchase=purchase,
        first_leg=first_leg,
        packing=packing,
        source=source,
    )
    row = next(
        (
            item
            for item in repo.list_cost_cards(conn, store["id"], target)
            if item["id"] == card_id
        ),
        None,
    )
    assert row is not None
    return {"created": created, "card": _cost_card(row)}


# --------------------------------------------------------------------------
# 结算单
# --------------------------------------------------------------------------
def _line(raw: Mapping, settlement: Mapping) -> dict:
    occurred = _date(raw.get("occurred_on"), "occurred_on")
    currency = str(raw.get("currency") or settlement["currency"])
    line = {
        "line_id": str(raw.get("line_id") or "").strip(),
        "settlement_id": str(settlement["id"]),
        "settlement_no": settlement["platform_no"],
        "product_id": raw.get("product_id"),
        "occurred_on": occurred,
        "currency": currency,
        "gross": _money(raw.get("gross"), "gross"),
        "fee": _money(raw.get("fee"), "fee"),
        "refund": _money(raw.get("refund"), "refund"),
        "net": _money(raw.get("net"), "net"),
    }
    if not line["line_id"]:
        raise FinanceBadRequest("结算单明细必须带 line_id")
    line["net"] = rules.net_amount(line)
    return line


def _settlement_lines(settlements: Sequence[Mapping], start: date, end: date) -> list[dict]:
    lines: list[dict] = []
    for settlement in settlements:
        raw = settlement["raw"] or {}
        raw_lines = raw.get("lines") or []
        for item in raw_lines:
            line = _line(item, settlement)
            if start <= line["occurred_on"] <= end:
                lines.append(line)
    return lines


def settlements(conn: psycopg.Connection, *, store_id, period: str | None = None) -> dict:
    store = _store(conn, store_id)
    if period:
        _, start, end = _period(period)
        rows = repo.list_settlements(conn, store["id"], start, end)
    else:
        rows = repo.list_settlements(conn, store["id"])
    return {
        "items": [
            {
                "id": str(row["id"]),
                "platform_no": row["platform_no"],
                "period_start": row["period_start"].isoformat(),
                "period_end": row["period_end"].isoformat(),
                "currency": row["currency"],
                "gross": rules.as_text(row["gross"]),
                "fee": rules.as_text(row["fee"]),
                "refund": rules.as_text(row["refund"]),
                "net": rules.as_text(row["net"]),
                "lines": (row["raw"] or {}).get("lines", []),
            }
            for row in rows
        ],
        "total": len(rows),
    }


def import_settlement(conn: psycopg.Connection, *, store_id, body: Mapping) -> dict:
    store = _store(conn, store_id)
    platform_no = str(body.get("platform_no") or "").strip()
    if not platform_no:
        raise FinanceBadRequest("结算单号必填")
    start = _date(body.get("period_start"), "period_start")
    end = _date(body.get("period_end"), "period_end")
    if start > end:
        raise FinanceBadRequest("period_start 不能晚于 period_end")
    currency = str(body.get("currency") or "").strip().upper()
    if not currency:
        raise FinanceBadRequest("币种必填")
    lines = list(body.get("lines") or [])
    line_ids = [str(item.get("line_id") or "") for item in lines]
    if any(not line_id for line_id in line_ids):
        raise FinanceBadRequest("每条明细必须带 line_id")
    if len(set(line_ids)) != len(line_ids):
        raise FinanceBadRequest("同结算单内 line_id 不能重复")
    raw = {
        "lines": lines,
        "source": "import",
        **{key: value for key, value in (body.get("raw") or {}).items() if key != "lines"},
    }
    settlement_id, created = repo.upsert_settlement(
        conn,
        store_id=store["id"],
        platform_no=platform_no,
        period_start=start,
        period_end=end,
        currency=currency,
        gross=_money(body.get("gross"), "gross"),
        fee=_money(body.get("fee"), "fee"),
        refund=_money(body.get("refund"), "refund"),
        net=_money(body.get("net"), "net"),
        raw=raw,
    )
    return {
        "id": str(settlement_id),
        "created": created,
        "platform_no": platform_no,
        "line_count": len(lines),
    }


# --------------------------------------------------------------------------
# 对账
# --------------------------------------------------------------------------
def reconcile(conn: psycopg.Connection, *, store_id, period: str) -> dict:
    store = _store(conn, store_id)
    period, start, end = _period(period)
    settlement_rows = repo.list_settlements(conn, store["id"], start, end)
    lines = _settlement_lines(settlement_rows, start, end)
    entries = repo.list_entries(conn, store["id"], start, end)
    entry_rows = [
        {
            "id": row["id"],
            "amount": row["amount"],
            "currency": row["currency"],
            "occurred_on": row["occurred_on"],
        }
        for row in entries
    ]
    pool = list(entry_rows)
    details: list[dict] = []
    statuses: list[str] = []
    for line in lines:
        result = rules.classify_line(line, pool)
        if result["entry_id"] is not None:
            pool = [item for item in pool if str(item["id"]) != result["entry_id"]]
        statuses.append(result["status"])
        details.append(
            {
                "line_id": line["line_id"],
                "settlement_no": line["settlement_no"],
                "product_id": None
                if line["product_id"] is None
                else str(line["product_id"]),
                "occurred_on": line["occurred_on"].isoformat(),
                "currency": line["currency"],
                "line_net": rules.as_text(line["net"]),
                "fee": rules.as_text(line["fee"]),
                **result,
            }
        )
    diff_counts = rules.count_diffs(statuses)
    matched = statuses.count(rules.MATCHED)
    rate = rules.match_rate(matched, len(lines))
    run_id = repo.insert_run(
        conn,
        store_id=store["id"],
        period=period,
        total_count=len(lines),
        matched_count=matched,
        diff_counts=diff_counts,
        details=details,
    )
    return {
        "run_id": str(run_id),
        "period": period,
        "total_count": len(lines),
        "matched_count": matched,
        "diff_counts": diff_counts,
        "match_rate": None if rate is None else str(rate),
        "below_threshold": rules.below_threshold(matched, len(lines)),
        "details": details,
        "note": "对账批次只读；重跑生成新批次",
    }


def list_runs(conn: psycopg.Connection, *, store_id, limit: int = 10) -> dict:
    store = _store(conn, store_id)
    rows = repo.list_runs(conn, store["id"], limit)
    return {
        "items": [
            {
                "run_id": str(row["id"]),
                "period": row["period"],
                "total_count": row["total_count"],
                "matched_count": row["matched_count"],
                "diff_counts": row["diff_counts"],
                "created_at": _iso(row["created_at"]),
            }
            for row in rows
        ],
        "total": len(rows),
    }


def run_detail(conn: psycopg.Connection, *, store_id, run_id) -> dict:
    store = _store(conn, store_id)
    row = repo.get_run(conn, _uuid(run_id, "run_id"))
    if row is None or row["store_id"] != store["id"]:
        raise FinanceNotFound("对账批次不存在")
    return {
        "run_id": str(row["id"]),
        "period": row["period"],
        "total_count": row["total_count"],
        "matched_count": row["matched_count"],
        "diff_counts": row["diff_counts"],
        "match_rate": None
        if row["total_count"] == 0
        else str(rules.match_rate(row["matched_count"], row["total_count"])),
        "details": row["details"],
        "created_at": _iso(row["created_at"]),
    }


# --------------------------------------------------------------------------
# 分录
# --------------------------------------------------------------------------
def entries(conn: psycopg.Connection, *, store_id, period: str | None = None) -> dict:
    store = _store(conn, store_id)
    if period:
        _, start, end = _period(period)
        rows = repo.list_entries(conn, store["id"], start, end)
    else:
        rows = repo.list_entries(conn, store["id"])
    return {
        "items": [
            {
                "id": str(row["id"]),
                "settlement_id": None
                if row["settlement_id"] is None
                else str(row["settlement_id"]),
                "entry_type": row["entry_type"],
                "amount": rules.as_text(row["amount"]),
                "currency": row["currency"],
                "occurred_on": row["occurred_on"].isoformat(),
                "fx_rate_used": None if row["fx_rate_used"] is None else str(row["fx_rate_used"]),
                "source": row["source"],
            }
            for row in rows
        ],
        "total": len(rows),
    }


# --------------------------------------------------------------------------
# 汇率
# --------------------------------------------------------------------------
def put_fx(conn: psycopg.Connection, *, rate_date, body: Mapping) -> dict:
    day = _date(rate_date, "rate_date")
    base = str(body.get("base_currency") or "").strip().upper()
    quote = str(body.get("quote_currency") or "").strip().upper()
    if not base or not quote:
        raise FinanceBadRequest("币种对必填")
    rate = _money(body.get("rate"), "rate")
    if rate is None or rate <= 0:
        raise FinanceBadRequest("汇率必须大于 0")
    source = str(body.get("source") or "manual").strip()
    fx_id = repo.upsert_fx(
        conn,
        base_currency=base,
        quote_currency=quote,
        rate_date=day,
        rate=rate,
        source=source,
    )
    return {
        "id": str(fx_id),
        "base_currency": base,
        "quote_currency": quote,
        "rate_date": day.isoformat(),
        "rate": str(rate),
        "source": source,
    }


def fx_rates(conn: psycopg.Connection, *, period: str | None = None) -> dict:
    start = end = None
    if period:
        _, start, end = _period(period)
    rows = repo.list_fx(conn, start, end)
    return {
        "items": [
            {
                "id": str(row["id"]),
                "base_currency": row["base_currency"],
                "quote_currency": row["quote_currency"],
                "rate_date": row["rate_date"].isoformat(),
                "rate": str(row["rate"]),
                "source": row["source"],
            }
            for row in rows
        ],
        "total": len(rows),
    }


# --------------------------------------------------------------------------
# 利润表（实时计算，不落表）
# --------------------------------------------------------------------------
def pnl(conn: psycopg.Connection, *, store_id, period: str) -> dict:
    store = _store(conn, store_id)
    period, start, end = _period(period)
    settlement_rows = repo.list_settlements(conn, store["id"], start, end)
    lines = _settlement_lines(settlement_rows, start, end)
    cards = repo.list_cost_cards(conn, store["id"])
    by_product: dict[uuid.UUID, list[Mapping]] = {}
    for card in cards:
        by_product.setdefault(card["product_id"], []).append(card)
    entries_rows = repo.list_entries(conn, store["id"], start, end)
    ad_entries = [row for row in entries_rows if row["entry_type"] == "ad"]

    rows: list[dict] = []
    gaps: list[dict] = []
    revenue_total = rules.money(0)
    landed_total = rules.money(0)
    fee_total = rules.money(0)
    refund_total = rules.money(0)
    complete = bool(lines)
    for line in lines:
        product_id = _uuid(line["product_id"], "product_id", required=False)
        card = (
            rules.pick_cost_card(by_product.get(product_id, []), line["occurred_on"])
            if product_id is not None
            else None
        )
        fx_row = (
            None
            if line["currency"] == rules.CNY
            else repo.get_fx(
                conn,
                base_currency=line["currency"],
                quote_currency=rules.CNY,
                rate_date=line["occurred_on"],
            )
        )
        rate = rules.fx_rate_value(line["currency"], fx_row)
        net_cny = rules.convert(line["net"], rate)
        landed = None if card is None else card["landed_cost"]
        landed_cny = rules.convert(landed, rate)
        fee_cny = rules.convert(line["fee"], rate)
        refund_cny = rules.convert(line["refund"], rate)
        row_complete = (
            line["net"] is not None and card is not None and rate is not None
        )
        if line["net"] is None:
            gaps.append({"kind": rules.GAP_NO_SETTLEMENT, "detail": f"{line['line_id']} 收入缺失"})
        if card is None:
            gaps.append(
                {
                    "kind": rules.GAP_NO_COST_CARD,
                    "detail": f"{line['line_id']} · 商品 {line['product_id']}",
                }
            )
        if rate is None:
            gaps.append(
                {
                    "kind": rules.GAP_NO_FX,
                    "detail": f"{line['currency']} / {line['occurred_on'].isoformat()}",
                }
            )
        if not row_complete:
            complete = False
        if net_cny is not None:
            revenue_total += net_cny
        if landed_cny is not None:
            landed_total += landed_cny
        if fee_cny is not None:
            fee_total += fee_cny
        if refund_cny is not None:
            refund_total += refund_cny
        rows.append(
            {
                "line_id": line["line_id"],
                "settlement_no": line["settlement_no"],
                "product_id": line["product_id"],
                "occurred_on": line["occurred_on"].isoformat(),
                "currency": line["currency"],
                "gross": rules.as_text(line["gross"]),
                "fee": rules.as_text(line["fee"]),
                "refund": rules.as_text(line["refund"]),
                "net": rules.as_text(line["net"]),
                "landed_cost": rules.as_text(landed),
                "fx_rate": None if rate is None else str(rate),
                "fx_date": None if fx_row is None else fx_row["rate_date"].isoformat(),
                "fx_source": None if fx_row is None else fx_row["source"],
                "net_cny": rules.as_text(net_cny),
                "landed_cny": rules.as_text(landed_cny),
                "gross_profit_cny": rules.as_text(
                    None if net_cny is None or landed_cny is None else net_cny - landed_cny
                ),
                "cost_card_source": None if card is None else card["source"],
                "complete": row_complete,
            }
        )

    ads_total = rules.money(0)
    ads_complete = True
    if not ad_entries:
        complete = False
        ads_complete = False
        gaps.append({"kind": rules.GAP_NO_ADS, "detail": "期间没有广告流水，利润不按 0 计算"})
    for entry in ad_entries:
        fx_row = (
            None
            if entry["currency"] == rules.CNY
            else repo.get_fx(
                conn,
                base_currency=entry["currency"],
                quote_currency=rules.CNY,
                rate_date=entry["occurred_on"],
            )
        )
        rate = rules.fx_rate_value(entry["currency"], fx_row)
        converted = rules.convert(entry["amount"], rate)
        if converted is None:
            complete = False
            ads_complete = False
            gaps.append(
                {
                    "kind": rules.GAP_NO_FX,
                    "detail": f"广告流水 {entry['source']} · {entry['currency']} / {entry['occurred_on'].isoformat()}",
                }
            )
        else:
            ads_total += converted

    profit = (
        None
        if not complete
        else rules.q2(revenue_total - landed_total - ads_total)
    )
    if not lines:
        gaps.append({"kind": rules.GAP_NO_SETTLEMENT, "detail": f"{period} 没有结算单"})
    return {
        "store_id": str(store["id"]),
        "period": period,
        "rows": rows,
        "totals": {
            "revenue_cny": rules.as_text(revenue_total),
            "landed_cny": rules.as_text(landed_total),
            "fee_cny": rules.as_text(fee_total),
            "refund_cny": rules.as_text(refund_total),
            "ads_cny": rules.as_text(ads_total),
            "profit_cny": rules.as_text(profit),
        },
        "ads_complete": ads_complete,
        "complete": complete,
        "gaps": gaps,
        "formula": "利润 = 结算净额 − 落地成本 − 广告花费；平台费与退款已包含在结算净额中",
        "note": "发生日汇率；禁止用当前汇率回算历史；缺项标「不完整」不给数",
    }
