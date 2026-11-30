"""B1 票 02：R-01~R-12 纯函数正反用例。"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.domains.sourcing.domain import rules


def test_validate_offer_accepts_complete_item() -> None:
    assert rules.validate_offer(
        {"external_id": "123456", "title": "收纳盒", "source_type": "ali1688"}
    ) == []


def test_validate_offer_rejects_bad_external_id() -> None:
    assert rules.validate_offer(
        {"external_id": "12ab", "title": "收纳盒", "source_type": "ali1688"}
    ) == ["外部编号必须是 5–20 位纯数字"]
    assert rules.validate_offer(
        {"external_id": "1" * 21, "title": "收纳盒", "source_type": "ali1688"}
    ) == ["外部编号必须是 5–20 位纯数字"]


def test_validate_offer_allows_missing_external_id() -> None:
    assert rules.validate_offer({"title": "手工货", "source_type": "manual"}) == []


def test_validate_offer_rejects_empty_title_and_bad_source() -> None:
    reasons = rules.validate_offer({"external_id": "12345", "title": "  ", "source_type": "x"})
    assert "标题不能为空" in reasons
    assert "来源类型不合法" in reasons


def test_batch_size_limit_is_fifty() -> None:
    assert rules.check_batch_size(50) is None
    assert rules.check_batch_size(51) is not None


def test_dedupe_batch_keeps_last_and_records_conflict() -> None:
    items = [
        {"external_id": "12345", "title": "第一条"},
        {"external_id": "12345", "title": "最后一条"},
        {"external_id": None, "title": "手工一"},
        {"external_id": None, "title": "手工二"},
    ]
    kept, conflicts = rules.dedupe_batch(items)
    assert [item["title"] for item in kept] == ["最后一条", "手工一", "手工二"]
    assert len(conflicts) == 1


def test_supplier_score_requires_all_five() -> None:
    score = rules.supplier_score(
        Decimal("0.8"), Decimal("4.5"), True, True, False
    )
    expected = (
        Decimal("0.30") * Decimal("0.8")
        + Decimal("0.25") * (Decimal("4.5") / Decimal("5"))
        + Decimal("0.15")
        + Decimal("0.15")
        + Decimal("0")
    ) * 100
    assert score == expected.quantize(Decimal("0.1"))


def test_supplier_score_missing_one_is_pending() -> None:
    assert rules.supplier_score(Decimal("0.8"), None, True, True, True) is None
    assert rules.supplier_score(Decimal("0.8"), Decimal("4.5"), None, True, True) is None


def test_confidence_by_source() -> None:
    assert rules.confidence_for("ali1688") == Decimal("0.80")
    assert rules.confidence_for("erp") == Decimal("0.95")
    assert rules.confidence_for("manual") == Decimal("1.00")
    assert rules.confidence_for("model", manual_or_locked=True) == Decimal("1.00")
    assert rules.confidence_for("unknown") is None


def test_protected_sources() -> None:
    assert rules.is_protected_source("manual")
    assert rules.is_protected_source("model")
    assert not rules.is_protected_source("ali1688")


def test_completeness_counts_only_required_fields() -> None:
    required = ["title", "cost_cents", "weight_g"]
    result = rules.completeness(required, {"title": "收纳盒", "cost_cents": 0})
    assert result.score == 66
    assert result.covered == ["title", "cost_cents"]
    assert result.missing == ["weight_g"]
    assert rules.completeness([], {"title": "x"}).is_unknown


def test_completeness_treats_zero_as_present_and_blank_as_missing() -> None:
    result = rules.completeness(["cost_cents", "weight_g"], {"cost_cents": 0, "weight_g": ""})
    assert result.covered == ["cost_cents"]
    assert result.missing == ["weight_g"]


def test_readiness_states() -> None:
    required = ["title", "main_image", "weight_g"]
    assert rules.readiness(required, {"title": "x", "weight_g": 1}) == "bad"
    assert rules.readiness(required, {"title": "x", "main_image": "a.png"}) == "warning"
    assert (
        rules.readiness(required, {"title": "x", "main_image": "a.png", "weight_g": 1})
        == "ok"
    )
    assert rules.readiness([], {}) == "unknown"


def test_attention_needed_only_when_status_ready_but_not_ok() -> None:
    assert rules.attention_needed("ready", "warning")
    assert rules.attention_needed("completed", "bad")
    assert not rules.attention_needed("draft", "warning")


def test_duplicate_asset() -> None:
    assert rules.duplicate_asset(["fp1", "fp2"], "fp2")
    assert not rules.duplicate_asset(["fp1"], "fp3")


def test_variant_limit() -> None:
    assert not rules.variant_limit_exceeded(20)
    assert rules.variant_limit_exceeded(21)


def test_evidence_is_complete() -> None:
    record = {
        "source_type": "ali1688",
        "value_path": "$.title",
        "collected_at": datetime.now(timezone.utc),
        "is_missing": False,
    }
    assert rules.evidence_is_complete(record)
    incomplete = dict(record)
    incomplete.pop("value_path")
    assert not rules.evidence_is_complete(incomplete)
