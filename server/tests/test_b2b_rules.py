"""B2B 票 02：规则 R-01~R-14 与 22 项预检逐项用例。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.domains.listing.domain import prechecks, rules


def ctx(**overrides):
    description = (
        "Aluminum frame camping chair with carry bag. "
        "Lightweight and foldable for camping fishing and balcony use. "
        "Supports up to 120 kg and folds to twelve centimeters thick. "
        "The package includes one chair one carry bag and one user guide."
    )
    values = {
        "title": "Foldable Camping Chair Portable Aluminum Outdoor",
        "language": "en",
        "description": description,
        "bullets": [
            "Aluminum frame supports up to 120 kg",
            "Folds to 12 cm with carry bag",
            "Lightweight for camping and fishing",
        ],
        "keywords": "camping chair outdoor",
        "images": [{"width": 800, "height": 800}],
        "attributes": {
            "title": {"value": "Foldable Camping Chair", "source": "ali1688", "confidence": 0.8},
            "brand": {"value": "No Brand", "source": "manual", "confidence": 1.0},
            "weight_g": {"value": "1200", "source": "ali1688", "confidence": 0.8},
            "main_image": {"value": "1.png", "source": "ali1688", "confidence": 0.8},
        },
        "category_required": ["title", "brand", "weight_g", "main_image"],
        "category_leaf": "leaf-1",
        "category_verified": True,
        "brand": "No Brand",
        "price_cents": 2490,
        "stock": 10,
        "skus": [{"sku": "CHAIR-BLK", "variant": "Black"}],
        "package": {"weight_g": 500, "dimensions": {"length": 520, "width": 480, "height": 120}},
        "compliance": {"dangerous": True, "battery": True, "carcinogen": True, "declaration": True},
        "platform_errors": [],
        "scheduled_at": None,
    }
    values.update(overrides)
    return values


def test_valid_context_passes_all_22() -> None:
    result = prechecks.run_prechecks(ctx())
    assert result.total == 22
    assert result.hard_fail == 0
    assert result.ready_allowed is True


def test_reminder_does_not_block_ready() -> None:
    result = prechecks.run_prechecks(ctx(category_verified=False))
    item4 = next(item for item in result.items if item.number == 4)
    assert item4.passed is False
    assert item4.hard is False
    assert result.reminders == 1
    assert result.ready_allowed is True


@pytest.mark.parametrize(
    ("number", "overrides"),
    [
        (1, {"title": "short"}),
        (2, {"language": "en", "title": "折叠户外椅 便携露营款 铝合金克米特椅 户外钓鱼椅"}),
        (3, {"category_leaf": ""}),
        (5, {"brand": ""}),
        (6, {"keywords": "x" * 251}),
        (7, {"images": []}),
        (8, {"images": [{"width": 599, "height": 599}]}),
        (9, {"images": [{"width": 800, "height": 800}] * 10}),
        (10, {"description": ""}),
        (11, {"description": "too short"}),
        (12, {"bullets": ["one", "two"]}),
        (13, {"bullets": ["x" * 221, "ok", "ok"]}),
        (14, {"category_required": ["title", "voltage"]}),
        (15, {"attributes": {**ctx()["attributes"], "weight_g": {"value": "1", "source": "model", "confidence": 0.9}}}),
        (16, {"price_cents": 0}),
        (17, {"stock": 0}),
        (18, {"skus": [{"sku": "A", "variant": "x"}, {"sku": "A", "variant": "y"}]}),
        (19, {"package": {"weight_g": 0, "dimensions": {"length": 1, "width": 1, "height": 1}}}),
        (20, {"compliance": {"dangerous": True, "battery": False, "carcinogen": True, "declaration": True}}),
        (21, {"platform_errors": ["CATEGORY_NOT_ELIGIBLE"]}),
        (
            22,
            {"scheduled_at": datetime.now(timezone.utc) - timedelta(hours=1)},
        ),
    ],
)
def test_each_check_can_fail(number: int, overrides: dict) -> None:
    result = prechecks.run_prechecks(ctx(**overrides))
    item = next(item for item in result.items if item.number == number)
    assert item.passed is False, f"第 {number} 项应失败"
    assert item.fix, f"第 {number} 项缺少修法文案"


def test_check_8_boundaries_and_square_reminder() -> None:
    passed = prechecks.run_prechecks(ctx(images=[{"width": 600, "height": 600}]))
    assert next(i for i in passed.items if i.number == 8).passed is True

    rect = prechecks.run_prechecks(ctx(images=[{"width": 800, "height": 620}]))
    item = next(i for i in rect.items if i.number == 8)
    assert item.passed is True
    assert "非正方形" in item.note


def test_check_15_expands_dynamically() -> None:
    result = prechecks.run_prechecks(
        ctx(
            attributes={
                **ctx()["attributes"],
                "weight_g": {"value": "1200", "source": "model", "confidence": 0.9},
                "dimensions": {"value": "520x480x120", "source": "manual", "confidence": 0.5},
            }
        )
    )
    fifteen = [item for item in result.items if item.number == 15]
    assert len(fifteen) == 2
    assert result.total == 23


def test_country_language_and_title() -> None:
    assert rules.country_language("US") == "en"
    assert rules.country_language("UK") == "en"
    assert rules.country_language("CA") == "en"
    assert rules.country_language("DE") is None
    title = rules.build_title("Base", "Black", "Aluminum", limit=12)
    assert len(title) <= 12


def test_copy_gate_catches_all_four_classes() -> None:
    reasons = rules.copy_gate("Best 100% cure, 迪士尼 治疗", "en")
    assert any("中文字符" in reason for reason in reasons)
    assert any("绝对化" in reason for reason in reasons)
    assert any("医疗功效" in reason for reason in reasons)
    assert any("品牌 IP" in reason for reason in reasons)


def test_attribute_gate_rules() -> None:
    assert rules.gate_passes(rules.attribute_gate({}))
    reasons = rules.attribute_gate(
        {"weight_g": {"value": "1", "source": None, "confidence": 0.9}}
    )
    assert "没有来源" in reasons[0]
    reasons = rules.attribute_gate(
        {"weight_g": {"value": "1", "source": "manual", "confidence": 0.5}}
    )
    assert "置信度" in reasons[0]
