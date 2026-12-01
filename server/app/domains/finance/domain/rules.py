"""B5A 资金规则内核（R-01~R-13，纯函数，金额全程 Decimal）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

DIFF_KEYS = ("fee_diff", "no_entry", "amount_mismatch", "date_diff")
MATCHED = "matched"
DATE_TOLERANCE_DAYS = 1
CANDIDATE_WINDOW_DAYS = 7
MATCH_RATE_THRESHOLD = Decimal("0.95")
CNY = "CNY"

GAP_NO_SETTLEMENT = "缺结算单"
GAP_NO_FX = "当日无汇率"
GAP_NO_COST_CARD = "无生效成本卡"
GAP_NO_ADS = "广告数据缺失"


class MoneyError(ValueError):
    """金额非法：不用浮点、不接受空串。"""


def money(value) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, float):
        raise MoneyError("金额不接受浮点入参，请传定点小数字符串")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise MoneyError(f"金额不合法：{value}") from exc


def money_or_none(value) -> Decimal | None:
    try:
        return money(value)
    except MoneyError:
        return None


def q2(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Decimal("0.01"))


def as_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(q2(value))


def same_money(left: Decimal | None, right: Decimal | None) -> bool:
    """R-02：精确相等；差 0.01 即不匹配，不四舍五入掩盖。"""
    return left is not None and right is not None and left == right


# --------------------------------------------------------------------------
# R-07 成本卡择取
# --------------------------------------------------------------------------
def pick_cost_card(cards: Sequence[Mapping], occurred_on: date) -> Mapping | None:
    eligible = [
        card
        for card in cards
        if card["effective_date"] <= occurred_on and card.get("landed_cost") is not None
    ]
    if not eligible:
        return None
    return max(eligible, key=lambda card: card["effective_date"])


# --------------------------------------------------------------------------
# R-08 / R-09 对账判定
# --------------------------------------------------------------------------
def _days(left: date, right: date) -> int:
    return abs((left - right).days)


def classify_line(line: Mapping, entries: Sequence[Mapping]) -> dict:
    """按「找到入账 → 金额 → 日期」的顺序判四类之一。

    line: {line_id, net, fee, currency, occurred_on}
    entry: {id, amount, currency, occurred_on}
    """
    candidates = [
        entry
        for entry in entries
        if entry["currency"] == line["currency"]
        and _days(entry["occurred_on"], line["occurred_on"]) <= CANDIDATE_WINDOW_DAYS
    ]
    if not candidates:
        return {"status": "no_entry", "entry_id": None, "date_diff": None, "amount_diff": None}

    exact = [
        entry
        for entry in candidates
        if same_money(entry["amount"], line["net"])
    ]
    if exact:
        best = min(exact, key=lambda entry: _days(entry["occurred_on"], line["occurred_on"]))
        diff_days = _days(best["occurred_on"], line["occurred_on"])
        if diff_days <= DATE_TOLERANCE_DAYS:
            return {
                "status": MATCHED,
                "entry_id": str(best["id"]),
                "date_diff": diff_days,
                "amount_diff": "0.00",
            }
        return {
            "status": "date_diff",
            "entry_id": str(best["id"]),
            "date_diff": diff_days,
            "amount_diff": "0.00",
        }

    fee = line.get("fee")
    if fee is not None and fee > 0:
        fee_matches = [
            entry
            for entry in candidates
            if abs(entry["amount"] - line["net"]) == fee
            and _days(entry["occurred_on"], line["occurred_on"]) <= DATE_TOLERANCE_DAYS
        ]
        if fee_matches:
            best = min(fee_matches, key=lambda entry: _days(entry["occurred_on"], line["occurred_on"]))
            diff = entry_diff(best, line)
            return {
                "status": "fee_diff",
                "entry_id": str(best["id"]),
                "date_diff": _days(best["occurred_on"], line["occurred_on"]),
                "amount_diff": str(q2(diff)),
            }

    best = min(candidates, key=lambda entry: abs(entry["amount"] - line["net"]))
    return {
        "status": "amount_mismatch",
        "entry_id": str(best["id"]),
        "date_diff": _days(best["occurred_on"], line["occurred_on"]),
        "amount_diff": str(q2(entry_diff(best, line))),
    }


def entry_diff(entry: Mapping, line: Mapping) -> Decimal:
    difference = entry["amount"] - line["net"]
    return abs(difference)


def count_diffs(statuses: Sequence[str]) -> dict[str, int]:
    counts = {key: 0 for key in DIFF_KEYS}
    for status in statuses:
        if status != MATCHED:
            counts[status] += 1
    return counts


def match_rate(matched: int, total: int) -> Decimal | None:
    if total == 0:
        return None
    return (Decimal(matched) / Decimal(total)).quantize(Decimal("0.0001"))


def below_threshold(matched: int, total: int) -> bool:
    rate = match_rate(matched, total)
    return rate is not None and rate < MATCH_RATE_THRESHOLD


# --------------------------------------------------------------------------
# R-03 发生日汇率
# --------------------------------------------------------------------------
def fx_rate_value(currency: str, rate_row: Mapping | None) -> Decimal | None:
    if currency == CNY:
        return Decimal("1")
    if rate_row is None or rate_row.get("rate") is None:
        return None
    return rate_row["rate"]


def convert(amount: Decimal | None, rate: Decimal | None) -> Decimal | None:
    if amount is None or rate is None:
        return None
    return q2(amount * rate)


# --------------------------------------------------------------------------
# R-05 利润表
# --------------------------------------------------------------------------
def net_amount(line: Mapping) -> Decimal | None:
    if line.get("net") is not None:
        return line["net"]
    gross = line.get("gross")
    fee = line.get("fee")
    refund = line.get("refund")
    if gross is None or fee is None or refund is None:
        return None
    return q2(gross - fee - refund)


def period_bounds(period: str) -> tuple[date, date]:
    """`YYYY-MM` → 当月首尾日；非法直接拒绝。"""
    try:
        year_text, month_text = period.split("-")
        year = int(year_text)
        month = int(month_text)
        if month < 1 or month > 12:
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"期间格式应为 YYYY-MM：{period}") from exc
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, month + 1, 1) - timedelta(days=1)
    return start, end
