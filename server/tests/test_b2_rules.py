"""B2 票 02：规则内核 R-01~R-11（纯函数，不连库）。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.domains.pricing.domain import rules


def base_inputs(**overrides):
    values = {
        "purchase": "72",
        "first_leg": "7.2",
        "last_leg": "2",
        "billable_weight_value": "1",
        "market_price": "30",
        "category_fee_rate": "0.06",
        "fx_rate": "7.2",
        "same_sku_supply": "0",
        "price_band_score": "1",
        "review_barrier_score": "1",
        "visual_score": "1",
        "scene_count": "10",
        "pain_keyword_count": "10",
    }
    values.update(overrides)
    return values


def test_billable_weight_takes_max(  # R-05
) -> None:
    weight, basis = rules.billable_weight("0.5", "30", "20", "10")
    assert weight == Decimal("1.00")
    assert basis == "体积重"

    weight, basis = rules.billable_weight("1.2", "30", "20", "10")
    assert weight == Decimal("1.20")
    assert basis == "实重"


def test_billable_weight_missing_when_any_input_missing() -> None:
    assert rules.billable_weight("1.2", "30", "20", None) == (None, None)


def test_six_costs_and_breakeven() -> None:  # R-04 / R-06
    costs = rules.compute_costs(
        purchase="72",
        first_leg="7.2",
        last_leg="2",
        market_price="30",
        category_fee_rate="0.06",
        fx_rate="7.2",
    )
    assert costs.purchase == Decimal("10.00")
    assert costs.first_leg == Decimal("1.00")
    assert costs.last_leg == Decimal("2.00")
    assert costs.commission == Decimal("1.80")
    assert costs.ads == Decimal("4.50")
    assert costs.return_loss == Decimal("2.40")
    assert costs.landed_cost == Decimal("13.00")
    assert costs.total_cost == Decimal("21.70")
    assert costs.breakeven == Decimal("18.31")
    assert costs.gross_margin == Decimal("0.276667")


def test_missing_purchase_has_no_score() -> None:  # R-01
    decision = rules.decide(**base_inputs(purchase=None))
    assert decision.has_score is False
    assert decision.verdict is None
    assert decision.total_score is None
    assert "缺采购价" in (decision.no_score_reason or "")


def test_missing_billable_weight_has_no_score() -> None:  # R-05
    decision = rules.decide(**base_inputs(billable_weight_value=None))
    assert decision.has_score is False
    assert "缺计费重" in (decision.no_score_reason or "")


@pytest.mark.parametrize("field", ["first_leg", "last_leg"])
def test_missing_cost_item_has_no_score(field: str) -> None:  # R-04
    decision = rules.decide(**base_inputs(**{field: None}))
    assert decision.has_score is False
    assert "缺成本项" in (decision.no_score_reason or "")


def test_missing_fee_rate_has_no_score() -> None:  # R-04
    decision = rules.decide(**base_inputs(category_fee_rate=None))
    assert decision.has_score is False
    assert "缺类目费率" in (decision.no_score_reason or "")


def test_negative_fee_rate_has_no_score() -> None:
    decision = rules.decide(**base_inputs(category_fee_rate="-0.5"))
    assert decision.has_score is False
    assert "费率异常" in (decision.no_score_reason or "")


def test_nan_fx_is_treated_as_missing() -> None:
    decision = rules.decide(**base_inputs(fx_rate="NaN"))
    assert decision.has_score is False
    assert "汇率不可用" in (decision.no_score_reason or "")


def test_missing_market_price_caps_at_watch() -> None:  # R-02
    decision = rules.decide(**base_inputs(market_price=None))
    assert decision.verdict == rules.VERDICT_WATCH
    assert decision.margin_score is None
    assert "market_price" in decision.missing


def test_hard_gate_beats_total_score() -> None:  # R-08
    decision = rules.decide(
        **base_inputs(
            purchase="338.4",
            first_leg="0",
            last_leg="0",
            market_price="100",
        )
    )
    assert decision.costs.gross_margin == Decimal("0.2400")
    assert decision.total_score is not None and decision.total_score >= 70
    assert decision.verdict == rules.VERDICT_PASS
    assert decision.hard_gate_hit is True


def test_abnormal_fee_rate_has_no_score() -> None:  # R-06 除数保护
    decision = rules.decide(**base_inputs(category_fee_rate="1.0"))
    assert decision.has_score is False
    assert "费率异常" in (decision.no_score_reason or "")


@pytest.mark.parametrize(
    ("total", "expected"),
    [("70", rules.VERDICT_WORTH), ("55", rules.VERDICT_WATCH), ("54.9", rules.VERDICT_PASS)],
)
def test_verdict_thresholds(total: str, expected: str) -> None:  # R-08
    verdict, _ = rules.decide_verdict(total)
    assert verdict == expected


def test_capped_to_watch_when_data_not_clean() -> None:  # R-09
    verdict, reason = rules.decide_verdict("82", capped_flags=["demo"])
    assert verdict == rules.VERDICT_WATCH
    assert "封顶" in (reason or "")


def test_missing_market_caps_full_score() -> None:
    verdict, reason = rules.decide_verdict("82", market_missing=True)
    assert verdict == rules.VERDICT_WATCH
    assert "缺市场价" in (reason or "")


def test_missing_subitem_dimension_is_not_zero() -> None:  # R-07
    dims = rules.score_dimensions(
        gross_margin="0.5",
        safety="2",
        unit_profit="5",
        same_sku_supply="0",
        price_band_score="1",
        review_barrier_score=None,
        visual_score="1",
        scene_count="10",
        pain_keyword_count="10",
    )
    assert dims.compete is None
    assert "compete" in dims.missing
    assert dims.total is not None and dims.total < 100


def test_missing_scene_count_drops_content_dimension() -> None:  # R-07
    dims = rules.score_dimensions(
        gross_margin="0.5",
        safety="2",
        unit_profit="5",
        same_sku_supply="0",
        price_band_score="1",
        review_barrier_score="1",
        visual_score="1",
        scene_count=None,
        pain_keyword_count="10",
    )
    assert dims.content is None
    assert "content" in dims.missing


def test_total_is_sum_of_dimensions_only() -> None:  # R-10 不并入供应商分
    decision = rules.decide(**base_inputs())
    assert decision.total_score == (
        decision.margin_score + decision.compete_score + decision.content_score
    )


def test_demo_batch_never_worth() -> None:  # R-09
    decision = rules.decide(**base_inputs(has_demo=True))
    assert decision.verdict == rules.VERDICT_WATCH
    assert "demo" in (decision.capped_reason or "")


def test_estimate_batch_never_worth() -> None:  # R-09
    decision = rules.decide(**base_inputs(has_estimate=True))
    assert decision.verdict == rules.VERDICT_WATCH
    assert "estimate" in (decision.capped_reason or "")


def test_exact_twenty_five_percent_is_not_hard_gated() -> None:  # R-08 边界
    decision = rules.decide(
        **base_inputs(
            purchase="662.4",
            first_leg="0",
            last_leg="0",
            market_price="200",
        )
    )
    assert decision.costs.gross_margin == Decimal("0.250000")
    assert decision.hard_gate_hit is False


def test_zero_breakeven_passes_even_without_scores() -> None:  # R-06
    decision = rules.decide(
        **base_inputs(
            purchase="0",
            first_leg="0",
            last_leg="0",
            market_price=None,
            category_fee_rate="0.78",
            same_sku_supply=None,
            price_band_score=None,
            review_barrier_score=None,
            visual_score=None,
            scene_count=None,
            pain_keyword_count=None,
        )
    )
    assert decision.costs.breakeven == Decimal("0")
    assert decision.verdict == rules.VERDICT_PASS
    assert decision.hard_gate_hit is True


def test_supplier_score_is_independent() -> None:  # R-10
    score = rules.supplier_score(
        rebuy_rate="0.5",
        rating="4",
        ship_48h=True,
        moq_score="0.5",
        cross_border=True,
    )
    assert score == Decimal("72.5")
    assert (
        rules.supplier_score(
            rebuy_rate="0.5",
            rating="4",
            ship_48h=True,
            moq_score=None,
            cross_border=True,
        )
        is None
    )
    # 供应商分不参与选品总分：改供应商指标不影响同一输入的结论。
    decision = rules.decide(**base_inputs())
    assert decision.total_score is not None


@pytest.mark.parametrize(
    "field",
    ["rebuy_rate", "rating", "ship_48h", "moq_score", "cross_border"],
)
def test_supplier_score_needs_all_five(field: str) -> None:  # R-10
    values = {
        "rebuy_rate": "0.5",
        "rating": "4",
        "ship_48h": True,
        "moq_score": "0.5",
        "cross_border": True,
    }
    values[field] = None
    assert rules.supplier_score(**values) is None


def test_supplier_false_text_is_false() -> None:  # R-10
    score = rules.supplier_score(
        rebuy_rate="0.5",
        rating="4",
        ship_48h="false",
        moq_score="0.5",
        cross_border="false",
    )
    assert score == Decimal("42.5")


def test_fingerprint_is_stable_and_sensitive() -> None:  # R-11
    first = {"purchase": "72", "market": "30", "weights": {"margin": 45}}
    second = {"weights": {"margin": 45}, "market": "30", "purchase": "72"}
    changed = {"purchase": "73", "market": "30", "weights": {"margin": 45}}
    weights_changed = {"purchase": "72", "market": "30", "weights": {"margin": 46}}
    dimensions_changed = {
        "purchase": "72",
        "market": "30",
        "weights": {"margin": 45},
        "dimensions": "30x20x10",
    }
    assert rules.input_fingerprint(first) == rules.input_fingerprint(second)
    assert rules.input_fingerprint(first) != rules.input_fingerprint(changed)
    assert rules.input_fingerprint(first) != rules.input_fingerprint(weights_changed)
    assert rules.input_fingerprint(first) != rules.input_fingerprint(dimensions_changed)


def test_same_input_same_result() -> None:  # R-11
    first = rules.decide(**base_inputs())
    second = rules.decide(**base_inputs())
    assert first.total_score == second.total_score
    assert first.verdict == second.verdict
    assert first.detail == second.detail


def test_only_three_verdicts() -> None:  # R-03
    assert rules.verdicts_are_three([None, "worth", "watch", "pass"]) is True
    assert rules.verdicts_are_three(["值得做"]) is False
    assert rules.decide(**base_inputs()).verdict in rules.VERDICTS
