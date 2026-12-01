"""B4 票 02：规则内核 R-01~R-16（12 项预检 + 授权作废单点）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.domains.publish.domain import rules


def base_ctx(**overrides):
    ctx = {
        "content_type": "video",
        "store_ok": True,
        "account_ok": True,
        "product_id": "product-1",
        "media": [{"present": True, "checksum_ok": True}],
        "cover_ok": True,
        "copy": "English copy",
        "hashtags": ["#a", "#b", "#c"],
        "music": "none",
        "disclosure": "none",
        "ai_label": "no",
        "scheduled_at": datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc),
        "timezone": "America/New_York",
        "conflict_15m": False,
        "conflict_24h": False,
        "duplicate": False,
    }
    ctx.update(overrides)
    return ctx


def item(items, item_id):
    return next(entry for entry in items if entry["id"] == item_id)


def test_exactly_twelve_items_and_all_pass() -> None:
    items = rules.run_prechecks(base_ctx())
    assert len(items) == 12
    assert rules.precheck_passed(items)
    assert rules.precheck_warnings(items) == 0


def test_each_block_item_can_fail_individually() -> None:
    cases = {
        "store_account": {"account_ok": False},
        "media": {"media": [{"present": False, "checksum_ok": True}]},
        "copy": {"copy": ""},
        "music": {"music": "曲名文本"},
        "disclosure": {"disclosure": "unknown"},
        "ai_label": {"ai_label": "unknown"},
        "schedule": {"timezone": ""},
        "conflict": {"conflict_15m": True},
        "duplicate": {"duplicate": True},
    }
    for item_id, overrides in cases.items():
        items = rules.run_prechecks(base_ctx(**overrides))
        assert not item(items, item_id)["passed"], item_id
        assert not rules.precheck_passed(items), item_id
        assert item(items, item_id)["fix"], item_id


def test_copy_limit_differs_by_type() -> None:
    long_copy = "x" * 2300
    video_items = rules.run_prechecks(base_ctx(copy=long_copy))
    assert not item(video_items, "copy")["passed"]
    image_items = rules.run_prechecks(base_ctx(content_type="image", copy=long_copy))
    assert item(image_items, "copy")["passed"]
    too_long_image = rules.run_prechecks(base_ctx(content_type="image", copy="x" * 5001))
    assert not item(too_long_image, "copy")["passed"]


def test_confirm_items_do_not_block() -> None:
    items = rules.run_prechecks(
        base_ctx(product_id=None, cover_ok=False, hashtags=["#only"])
    )
    for item_id in ("product", "cover", "hashtags"):
        assert not item(items, item_id)["passed"]
        assert item(items, item_id)["level"] == rules.LEVEL_CONFIRM
    assert rules.precheck_passed(items)
    assert rules.precheck_warnings(items) == 3


def test_schedule_must_align_to_five_minute_slot() -> None:
    misaligned = datetime(2026, 12, 2, 9, 3, tzinfo=timezone.utc)
    items = rules.run_prechecks(base_ctx(scheduled_at=misaligned))
    assert not item(items, "schedule")["passed"]


def test_music_accepts_platform_library_only() -> None:
    assert rules.music_ok("library:123")
    assert rules.music_ok("auto")
    assert not rules.music_ok("Summer Vibes")


def test_invalidation_covers_four_categories() -> None:
    old = {"copy": "a", "hashtags": ["#a"], "media": [], "music": "none", "asset_key": "x",
           "scheduled_at": "09:00", "timezone": "UTC", "store_id": "s", "account_id": "a"}
    for field, value, reason in [
        ("copy", "b", "内容已变更"),
        ("scheduled_at", "10:00", "排期已变更"),
        ("account_id", "b", "店铺或账号已变更"),
    ]:
        new = {**old, field: value}
        assert reason in rules.invalidation_reasons(old=old, new=new)
    assert rules.invalidation_reasons(old=old, new=dict(old), precheck_changed=True) == [
        "预检重跑后计划值变化"
    ]
    assert rules.invalidation_reasons(old=old, new=dict(old)) == []


def test_platform_expiry_and_missed_grace() -> None:
    now = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
    assert rules.platform_precheck_expired(now - timedelta(seconds=1), now)
    assert not rules.platform_precheck_expired(now + timedelta(hours=1), now)

    assert rules.missed_or_publish(now - timedelta(seconds=10), now) == "publish"
    assert rules.missed_or_publish(now - timedelta(minutes=5), now) == "missed"
    assert rules.missed_or_publish(None, now) == "missed"
