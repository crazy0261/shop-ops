"""W4 商品档案验收：CRUD、字段来源、变更留痕、完整度、素材血缘、批量状态、CSV。"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from config import settings
from core import db, events
from core.errors import BadRequest
from modules.m2_product import service

_PIXEL_CANDIDATES = [
    settings.ROOT / "data" / "fixtures" / "images" / "storage_box.jpg",
    settings.ROOT / "docs" / "模板库" / "示例图" / "storage_box.jpg",  # 分享包不带 data/，用随包示例图兜底
]
PIXEL = next((p for p in _PIXEL_CANDIDATES if p.exists()), _PIXEL_CANDIDATES[0])


def make_product(**overrides) -> dict:
    payload = {
        "title": "折叠收纳箱 45L 深灰",
        "source_type": "manual",
        "source_ref": "TEST-001",
        "category_path": "家居收纳/收纳箱",
        "category_id": "home_storage",
        "cost_cny": "12.80",
        "weight_g": "920",
        "dims": "520×380×320",
        "dims_unit": "mm",
        "fields": {"material": "PP", "color": "深灰"},
        "status": "draft",
    }
    payload.update(overrides)
    return service.create_product(payload, workspace_id="demo", actor="test")


def test_create_read_update_and_field_sources():
    product = make_product()
    assert product["id"] > 0
    assert product["cost_cny"] == "12.80"
    assert product["dims"] == {"length_mm": 520, "width_mm": 380, "height_mm": 320}
    assert product["status"] == "draft"
    assert product["completeness"]["score"] == 88  # 缺主图

    detail = service.get_product(product["id"], "demo")
    assert detail["fields"]["material"]["source"] == "manual"
    assert detail["fields"]["material"]["confidence"] == 1.0
    assert detail["fields"]["cost_cny"]["source"] == "manual"

    updated = service.update_product(
        product["id"],
        patch={"title": "折叠收纳箱 45L 雾蓝", "cost_cny": "15.60"},
        fields={"color": "雾蓝"},
        note="人工核对后改",
        workspace_id="demo",
        actor="test",
    )
    assert updated["title"] == "折叠收纳箱 45L 雾蓝"
    assert updated["cost_cny"] == "15.60"
    assert updated["fields"]["color"]["value"] == "雾蓝"
    assert updated["fields"]["color"]["source"] == "manual"


def test_field_change_writes_event_and_timeline():
    product = make_product()
    before = db.query_one("SELECT COUNT(*) AS n FROM events WHERE type='product.field_changed'")["n"]
    service.update_product(
        product["id"], fields={"material": "牛津布"}, note="材质复核", workspace_id="demo", actor="test"
    )
    after = db.query_one("SELECT COUNT(*) AS n FROM events WHERE type='product.field_changed'")["n"]
    assert after == before + 1

    latest = db.query("SELECT type, payload_json, actor FROM events ORDER BY id DESC LIMIT 1")[0]
    payload = json.loads(latest["payload_json"])
    assert latest["type"] == "product.field_changed"
    assert payload["key"] == "material"
    assert payload["source"] == "manual"
    assert payload["old"] == "PP" and payload["new"] == "牛津布"

    timeline = service.timeline(product["id"], "demo", limit=10)
    assert any(item["type"] == "product.field_changed" for item in timeline)
    assert any(item["type"] == "product.created" for item in timeline)


def test_completeness_counts_missing_not_zero():
    product = make_product()
    service.attach_media(
        product["id"], workspace_id="demo", path=str(PIXEL), origin="generated",
        license_note="AI 生成测试图，仅本地演示", actor="test",
    )
    detail = service.get_product(product["id"], "demo")
    assert detail["completeness"]["score"] == 100
    assert detail["completeness"]["missing"] == []

    service.update_product(product["id"], fields={"color": ""}, workspace_id="demo", actor="test")
    detail = service.get_product(product["id"], "demo")
    assert detail["completeness"]["score"] == 88
    assert "color" in detail["completeness"]["missing"]
    assert detail["fields"].get("color") is None

    service.update_product(product["id"], fields={"color": "深灰"}, workspace_id="demo", actor="test")
    assert service.get_product(product["id"], "demo")["completeness"]["score"] == 100


def test_batch_status_and_list_filters():
    ids = [make_product(title=f"批量测试 {index}")["id"] for index in range(3)]
    result = service.batch_status(ids, "ready", workspace_id="demo", actor="test")
    assert result["updated"] == 3

    rows, total = service.list_products(workspace_id="demo", status="ready", page=1, size=50)
    assert total == 3
    assert all(row["status"] == "ready" for row in rows)

    rows, total = service.list_products(workspace_id="demo", has_image=False, page=1, size=50)
    assert total == 3

    rows, total = service.list_products(workspace_id="demo", min_completeness=90, page=1, size=50)
    assert total == 0

    with pytest.raises(BadRequest):
        service.batch_status(ids, "done", workspace_id="demo")


def test_media_dedupe_and_lineage():
    product = make_product()
    first = service.attach_media(
        product["id"], workspace_id="demo", path=str(PIXEL), origin="generated",
        license_note="AI 生成测试图，仅本地演示", actor="test",
    )
    second = service.attach_media(
        product["id"], workspace_id="demo", path=str(PIXEL), origin="generated",
        license_note="AI 生成测试图，仅本地演示", actor="test",
    )
    assert first["deduped"] is False
    assert second["deduped"] is True
    assert second["asset"]["id"] == first["asset"]["id"]
    assert db.query_one("SELECT COUNT(*) AS n FROM media_assets WHERE product_id = ?", (product["id"],))["n"] == 1
    assert db.query_one("SELECT COUNT(*) AS n FROM asset_lineage WHERE asset_id = ?", (first["asset"]["id"],))["n"] == 1
    assert Path(first["asset"]["path"]).exists()

    detail = service.get_product(product["id"], "demo")
    assert detail["assets"][0]["lineage"][0]["op"] == "tag"


def test_guard_passes_for_real_sources_and_blocks_ai_filled_param():
    product = make_product()
    guard = service.guard_check(product["id"], "demo")
    assert guard["pass"] is True

    db.execute(
        "UPDATE product_fields SET source = 'ai' WHERE workspace_id = ? AND product_id = ? AND key = 'weight_g'",
        ("demo", product["id"]),
    )
    blocked = service.guard_check(product["id"], "demo")
    assert blocked["pass"] is False
    assert any(item["code"] == "E_ATTR_AI_FABRICATED" for item in blocked["violations"])

    db.execute(
        "UPDATE product_fields SET source = 'manual' WHERE workspace_id = ? AND product_id = ? AND key = 'weight_g'",
        ("demo", product["id"]),
    )


def test_export_csv_is_utf8_bom_and_chinese(client):
    make_product()
    body = client.get("/api/v1/m2/export_csv").get_json()
    assert body["ok"] is True
    info = body["data"]
    path = settings.EXPORT_DIR / info["name"]
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    assert "商品ID" in text and "完整度" in text and "缺失字段" in text

    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert int(rows[0]["商品ID"]) > 0
    assert rows[0]["来源"] == "manual"


def test_api_roundtrip(client):
    resp = client.post("/api/v1/m2/product_create", json={
        "title": "API 建档测试", "source_type": "manual", "category_path": "家居收纳/收纳箱",
        "category_id": "home_storage", "cost_cny": "8.80", "weight_g": "300", "dims": "300×200×150",
        "fields": {"material": "PP", "color": "米白"},
    })
    assert resp.status_code == 200
    product = resp.get_json()["data"]
    assert product["id"] > 0

    detail = client.get(f"/api/v1/m2/product?id={product['id']}").get_json()
    assert detail["ok"] is True and detail["data"]["title"] == "API 建档测试"

    update = client.post("/api/v1/m2/product_update", json={
        "id": product["id"], "patch": {"cost_cny": "9.90"}, "fields": {"material": "牛津布"}, "note": "API 改"
    })
    assert update.status_code == 200
    assert update.get_json()["data"]["cost_cny"] == "9.90"

    timeline = client.get(f"/api/v1/m2/events?id={product['id']}").get_json()
    assert timeline["ok"] is True
    assert any(item["type"] == "product.field_changed" for item in timeline["data"])
