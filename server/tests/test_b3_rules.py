"""B3 票 02：采集与去重内核 R-01~R-09（纯函数，不连库）。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.domains.content.domain import rules


def facts(
    fingerprint: str | None = "00000000000000ff",
    duration: str | None = "12.00",
    author: str | None = "author-a",
    template: str | None = "模板A",
    likes: int | None = None,
) -> rules.SampleFacts:
    return rules.SampleFacts(
        fingerprint=fingerprint,
        duration_sec=None if duration is None else Decimal(duration),
        author=author,
        template=template,
        likes=likes,
    )


# R-01 ---------------------------------------------------------------------
def test_targets_max_five_and_no_silent_truncation() -> None:
    assert rules.parse_targets("a\nb\nc\nd\ne") == ["a", "b", "c", "d", "e"]
    with pytest.raises(rules.RuleViolation):
        rules.parse_targets("a\nb\nc\nd\ne\nf")


def test_per_target_default_and_range() -> None:
    assert rules.normalize_per_target(None) == 50
    assert rules.normalize_per_target(200) == 200
    with pytest.raises(rules.RuleViolation):
        rules.normalize_per_target(201)


def test_min_likes_includes_equality_and_missing_is_not_pass() -> None:
    assert rules.meets_min_likes(100, 100) is True
    assert rules.meets_min_likes(99, 100) is False
    assert rules.meets_min_likes(None, 100) is False
    assert rules.meets_min_likes(None, None) is True


# R-02 ---------------------------------------------------------------------
def test_collect_requires_connection() -> None:
    assert rules.collect_blocked_reason(connected=False) is not None
    assert rules.collect_blocked_reason(connected=True) is None


# R-03 ---------------------------------------------------------------------
def test_copy_right_note_required_for_authorized_and_own() -> None:
    rules.validate_copyright("unknown", None)
    with pytest.raises(rules.RuleViolation):
        rules.validate_copyright("own", "  ")
    with pytest.raises(rules.RuleViolation):
        rules.validate_copyright("authorized", None)
    rules.validate_copyright("own", "自有拍摄")


# R-04 ---------------------------------------------------------------------
def test_instagram_non_public_metrics_are_null_not_zero() -> None:
    cleaned, missing = rules.sanitize_metrics(
        "ins", {"likes": 10, "favorites": 3, "shares": 2}
    )
    assert cleaned["favorites"] is None
    assert cleaned["shares"] is None
    assert cleaned["likes"] == 10
    assert "favorites" in missing and "shares" in missing


# R-05 ---------------------------------------------------------------------
def test_all_three_conditions_must_hit() -> None:
    candidate = facts()
    assert rules.is_duplicate(candidate, facts())

    # 只命中指纹，但时长差 3 秒 → 不算重复。
    assert not rules.is_duplicate(candidate, facts(duration="15.00"))

    # 只命中时长，但指纹距离 9 → 不算重复。
    assert not rules.is_duplicate(candidate, facts(fingerprint="0000000000ffffff"))

    # 作者不同 → 不算重复。
    assert not rules.is_duplicate(candidate, facts(author="author-b"))


def test_empty_author_skips_author_condition() -> None:
    assert rules.is_duplicate(facts(author=None), facts(author="author-b"))
    assert rules.is_duplicate(facts(author=""), facts(author=None))


def test_missing_fingerprint_is_degraded_not_duplicate() -> None:
    status = rules.dedupe_status(facts(fingerprint=None), [facts()])
    assert status == rules.STATUS_DEGRADED
    counts = rules.count_statuses([status])
    assert counts["degraded"] == 1
    assert counts["duplicate"] == 0


# R-06 / R-07 --------------------------------------------------------------
def test_quota_keeps_best_three_and_leaves_original() -> None:
    samples = [
        facts(likes=10),
        facts(likes=30),
        facts(likes=20),
        facts(likes=5),
    ]
    statuses = rules.apply_quota(samples)
    assert statuses == ["kept", "kept", "kept", "quota_dropped"]
    counts = rules.count_statuses(statuses)
    assert counts == {"kept": 3, "duplicate": 0, "quota_dropped": 1, "degraded": 0}


def test_quota_keeps_the_strongest_when_new_better() -> None:
    samples = [facts(likes=10), facts(likes=20), facts(likes=30), facts(likes=99)]
    statuses = rules.apply_quota(samples)
    # 99 挤掉 10；被挤掉的只是标记，样本仍在列表里。
    assert statuses == ["quota_dropped", "kept", "kept", "kept"]
    assert len(samples) == 4


def test_quota_does_not_group_without_author_or_template() -> None:
    samples = [facts(author=None, likes=1) for _ in range(5)]
    assert set(rules.apply_quota(samples)) == {"kept"}


# R-08 ---------------------------------------------------------------------
def test_thresholds_are_constants_with_no_override() -> None:
    assert rules.FINGERPRINT_MAX_DISTANCE == 8
    assert rules.DURATION_MAX_DIFF_SEC == Decimal("2")
    assert rules.QUOTA_MAX_PER_AUTHOR_TEMPLATE == 3


# R-09 ---------------------------------------------------------------------
def test_cover_three_states_never_placeholder() -> None:
    assert rules.cover_state(official=True, temporary_frame=False) == "official"
    assert rules.cover_state(official=False, temporary_frame=True) == "temporary"
    assert rules.cover_state(official=False, temporary_frame=False) == "missing"
    assert rules.cover_url("missing", "/demo/placeholder.svg") is None
    assert rules.cover_url("temporary", "file:///tmp/frame.jpg") == "file:///tmp/frame.jpg"
