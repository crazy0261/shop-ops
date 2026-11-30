"""v2 合规闸门补充：参考原图不得直接发布 / 参考素材只可拆结构。"""

from __future__ import annotations

from core import guard


def test_reference_original_is_blocked_from_publish():
    result = guard.check("reference_publish", {
        "origin": "instagram",
        "rights_status": "reference_only",
        "is_reference": True,
        "transformed": False,
        "source_asset_id": 88,
        "output_asset_id": 88,
    })
    assert result["pass"] is False
    codes = {v["code"] for v in result["violations"]}
    assert "E_GUARD_REFERENCE_DIRECT" in codes
    assert "E_GUARD_REFERENCE_RIGHTS" in codes
    assert all(v.get("fix") and v.get("message") for v in result["violations"])


def test_reference_publish_passes_after_real_regeneration():
    result = guard.check("reference_publish", {
        "origin": "instagram",
        "rights_status": "licensed",
        "is_reference": True,
        "transformed": True,
        "new_asset_id": 99,
        "source_asset_id": 88,
        "output_asset_id": 99,
    })
    assert result["pass"] is True


def test_reference_reuse_only_allows_structure_not_pixels():
    allowed = guard.check("reference_reuse", {
        "reference_item_id": 7,
        "operation": "structure",
        "structure_only": True,
        "reuse_pixels": False,
        "prompt": "只参考构图、机位、光线与配色",
    })
    assert allowed["pass"] is True

    blocked = guard.check("reference_reuse", {
        "reference_item_id": 7,
        "operation": "edit",
        "structure_only": False,
        "reuse_pixels": True,
        "prompt": "原图复用，裁切后换底",
    })
    codes = {v["code"] for v in blocked["violations"]}
    assert "E_GUARD_REFERENCE_PIXELS" in codes
    assert "E_GUARD_REFERENCE_STRUCTURE_ONLY" in codes
