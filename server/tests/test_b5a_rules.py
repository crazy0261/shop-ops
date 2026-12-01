"""B5A 票 02：规则内核 R-01~R-13（择卡 / 四类差异 / 精度）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.domains.finance.domain import rules


def card(effective: str, landed: str | None) -> dict:
    return {
        "effective_date": date.fromisoformat(effective),
        "landed_cost": None if landed is None else Decimal(landed),
    }


def line(**overrides) -> dict:
    body = {
        "line_id": "L1",
        "net": Decimal("90.00"),
        "fee": Decimal("6.00"),
        "currency": "USD",
        "occurred_on": date(2026, 11, 15),
    }
    body.update(overrides)
    return body


def entry(amount: str, occurred: str, currency: str = "USD", entry_id: str = "e1") -> dict:
    return {
        "id": entry_id,
        "amount": Decimal(amount),
        "currency": currency,
        "occurred_on": date.fromisoformat(occurred),
    }


def test_pick_cost_card_takes_latest_effective_on_or_before() -> None:
    cards = [card("2026-10-01", "30.00"), card("2026-11-01", "35.00")]
    picked = rules.pick_cost_card(cards, date(2026, 11, 15))
    assert picked is not None
    assert picked["landed_cost"] == Decimal("35.00")


def test_pick_cost_card_skips_unusable_and_returns_none() -> None:
    cards = [card("2026-10-01", None), card("2026-12-01", "40.00")]
    assert rules.pick_cost_card(cards, date(2026, 11, 15)) is None


def test_classify_matched_with_one_day_tolerance() -> None:
    result = rules.classify_line(line(), [entry("90.00", "2026-11-16")])
    assert result["status"] == "matched"
    assert result["date_diff"] == 1


def test_classify_date_diff_over_one_day() -> None:
    result = rules.classify_line(line(), [entry("90.00", "2026-11-17")])
    assert result["status"] == "date_diff"
    assert result["date_diff"] == 2


def test_classify_fee_diff_when_difference_equals_fee() -> None:
    result = rules.classify_line(line(), [entry("96.00", "2026-11-15")])
    assert result["status"] == "fee_diff"
    assert result["amount_diff"] == "6.00"


def test_classify_amount_mismatch_other_difference() -> None:
    result = rules.classify_line(line(), [entry("100.00", "2026-11-15")])
    assert result["status"] == "amount_mismatch"
    assert result["amount_diff"] == "10.00"


def test_classify_no_entry_when_nothing_nearby() -> None:
    result = rules.classify_line(line(), [entry("90.00", "2026-10-01")])
    assert result["status"] == "no_entry"


def test_count_diffs_and_match_rate() -> None:
    statuses = ["matched", "fee_diff", "no_entry", "amount_mismatch", "date_diff"]
    counts = rules.count_diffs(statuses)
    assert counts == {"fee_diff": 1, "no_entry": 1, "amount_mismatch": 1, "date_diff": 1}
    assert rules.match_rate(1, 5) == Decimal("0.2000")
    assert rules.below_threshold(1, 5) is True
    assert rules.below_threshold(19, 20) is False


def test_money_rejects_float_and_compares_exactly() -> None:
    with pytest.raises(rules.MoneyError):
        rules.money(1.1)
    assert rules.same_money(Decimal("0.01"), Decimal("0.010"))
    assert not rules.same_money(Decimal("0.01"), Decimal("0.02"))


def test_net_amount_from_parts() -> None:
    assert rules.net_amount(
        {"gross": Decimal("100"), "fee": Decimal("6"), "refund": Decimal("4"), "net": None}
    ) == Decimal("90.00")
    assert rules.net_amount({"gross": Decimal("100"), "fee": None, "refund": None, "net": None}) is None


def test_fx_rate_same_currency_is_one_and_missing_is_none() -> None:
    assert rules.fx_rate_value("CNY", None) == Decimal("1")
    assert rules.fx_rate_value("USD", None) is None
    assert rules.fx_rate_value("USD", {"rate": Decimal("7.2")}) == Decimal("7.2")


def test_period_bounds() -> None:
    start, end = rules.period_bounds("2026-02")
    assert start == date(2026, 2, 1)
    assert end == date(2026, 2, 28)
    with pytest.raises(ValueError):
        rules.period_bounds("2026-13")
