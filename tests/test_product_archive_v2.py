"""商品档案 v2：就绪度、平台镜像筛选与「看到哪行就导出哪行」。

只跑临时库；不接真实店铺，不伪造平台数据。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from config import settings
from core.errors import BadRequest
from modules.m2_product import service

_PIXEL_CANDIDATES = [
    settings.ROOT / "data" / "fixtures" / "images" / "storage_box.jpg",
    settings.ROOT / "docs" / "模板库" / "示例图" / "storage_box.jpg",
]
PIXEL = next((p for p in _PIXEL_CANDIDATES if p.exists()), _PIXEL_CANDIDATES[0])


def make_product(**overrides) -> dict:
    payload = {
        "title": "测试档案 折叠收纳箱",
        "source_type": "manual",
        "source_ref": "ARCHIVE-TEST-001",
        "category_path": "家居收纳/收纳箱",
        "category_id": "home_storage",
        "cost_cny": "12.80",
        "weight_g": "920",
        "dims": "520×380×320",
        "dims_unit": "mm",
        "fields": {"material": "PP", "color": "深灰"},
        "status": "enriched",
    }
    payload.update(overrides)
    return service.create_product(payload, workspace_id="demo", actor="test")


def with_image(product: dict) -> dict:
    service.attach_media(
        product["id"], workspace_id="demo", path=str(PIXEL), origin="generated",
        license_note="测试图，仅本地夹具", actor="test",
    )
    return product


@pytest.fixture()
def three_products():
    complete = with_image(make_product(title="完整档案 A"))
    incomplete = make_product(title="缺字段 B", fields={"material": "PP"}, status="ready")
    archived = with_image(make_product(title="已归档 C"))
    service.batch_status([archived["id"]], "archived", workspace_id="demo", actor="test")
    return complete, incomplete, archived


def test_readiness_and_summary(three_products):
    complete, incomplete, archived = three_products
    detail = service.get_product(complete["id"], "demo")
    assert detail["readiness"]["ok"] is True
    assert detail["readiness"]["level"] == "ok"
    assert detail["image_count"] == 1

    missing = service.get_product(incomplete["id"], "demo")
    assert missing["readiness"]["ok"] is False
    assert missing["readiness"]["level"] == "bad"
    assert "main_image" in missing["completeness"]["missing"]

    summary = service.summary("demo")
    assert summary["total"] == 3
    assert summary["active_total"] == 2
    assert summary["archived"] == 1
    assert summary["ready_ok"] == 1
    assert summary["attention"] == 1
    assert summary["missing_products"] == 1
    assert summary["no_image"] == 1
    assert summary["unlisted"] == 1
    assert summary["all_test_data"] is True


def test_filters_are_applied_before_paging(three_products):
    rows, total = service.list_products(
        workspace_id="demo", ready_ok=True, page=1, size=50, exclude_archived=True
    )
    assert total == 1
    assert rows[0]["title"] == "完整档案 A"
    assert rows[0]["readiness"]["ok"] is True

    rows, total = service.list_products(workspace_id="demo", attention=True, page=1, size=50)
    assert total == 1
    assert rows[0]["title"] == "缺字段 B"

    rows, total = service.list_products(workspace_id="demo", unlisted=True, page=1, size=50)
    assert total == 1
    assert rows[0]["title"] == "完整档案 A"

    rows, total = service.list_products(workspace_id="demo", has_image=False, page=1, size=50)
    assert total == 1
    assert rows[0]["title"] == "缺字段 B"

    rows, total = service.list_products(
        workspace_id="demo", status="archived", page=1, size=50
    )
    assert total == 1
    assert rows[0]["title"] == "已归档 C"


def test_export_uses_same_filters_and_new_columns(three_products):
    rows = service.export_rows("demo", ready_ok=True, exclude_archived=True)
    assert len(rows) == 1
    row = rows[0]
    assert row["title"] == "完整档案 A"
    assert row["readiness"] == "可上架"
    assert row["variant_count"] == 0
    assert row["stock_total"] == ""
    assert row["listing_id"] == ""

    rows = service.export_rows("demo", has_image=False)
    assert len(rows) == 1
    assert rows[0]["title"] == "缺字段 B"


def test_api_filter_and_export_keep_same_row_count(three_products, client):
    body = client.get("/api/v1/m2/products?ready_ok=1&exclude_archived=1&size=50").get_json()
    assert body["ok"] is True
    assert body["meta"]["total"] == 1
    assert body["data"][0]["title"] == "完整档案 A"

    body = client.get("/api/v1/m2/products?attention=1&size=50").get_json()
    assert body["meta"]["total"] == 1
    assert body["data"][0]["title"] == "缺字段 B"

    body = client.get("/api/v1/m2/export_csv?has_image=0").get_json()
    assert body["ok"] is True
    assert body["data"]["rows"] == 1
    assert Path(body["data"]["path"]).exists() or body["data"]["url"]


def test_unknown_filter_value_is_rejected(three_products):
    with pytest.raises(BadRequest):
        service.list_products(workspace_id="demo", status="done")
    with pytest.raises(BadRequest):
        service.list_products(workspace_id="demo", source_type="unknown")
