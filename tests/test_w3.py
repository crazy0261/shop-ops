"""W3 货盘接入验收：三类货源解析、批量预览/落库、重导更新、pHash 判重、图搜无权限。"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from config import settings
from core import db
from modules.m1_sourcing.adapters.base import SourcingUnavailable
from modules.m1_sourcing import fixtures, service
from modules.m1_sourcing.adapters.ali1688 import Ali1688Adapter
from modules.m1_sourcing.adapters.erp import ErpAdapter
from modules.m1_sourcing.adapters.own_sheet import OwnSheetAdapter


@pytest.fixture(autouse=True)
def clean_uploads():
    """上传目录是按测试库临时目录走的；每个用例前清掉，避免跨用例文件数污染断言。"""
    import shutil

    shutil.rmtree(settings.DATA_DIR / "uploads", ignore_errors=True)
    yield


def build_fixtures(tmp_path: Path) -> dict:
    root = tmp_path / "fixtures"
    fixtures.build(root)
    return {
        "root": root,
        "own": {
            "path": str(root / "own_sheet.csv"),
            "image_origin": "generated",
            "license_note": "AI 生成测试图，仅本地演示，不可上架",
        },
        "erp": {
            "path": str(root / "erp_export.csv"),
            "image_origin": "generated",
            "license_note": "AI 生成测试图，仅本地演示，不可上架",
        },
        "ali": {"mode": "fixture", "fixture_file": str(root / "ali1688_snapshot.json")},
        "image": root / "images" / "storage_box.jpg",
    }


def test_three_adapters_parse_and_keep_decimal_strings(tmp_path):
    refs = build_fixtures(tmp_path)
    own = OwnSheetAdapter().fetch_many(refs["own"])
    erp = ErpAdapter().fetch_many(refs["erp"])
    ali = Ali1688Adapter().fetch_many(refs["ali"])

    assert len(own) == 34 and len(erp) == 33 and len(ali) == 33
    first = own[0]
    assert first.cost_cny == "12.80" and isinstance(first.cost_cny, str)
    assert first.weight_g == 680
    assert first.dims == {"length_mm": 400, "width_mm": 300, "height_mm": 250}
    assert first.attrs["material"] == "PP"
    assert first.missing == []
    assert all(p.source_type == "1688" for p in ali)
    assert ali[0].images[0].origin == "generated"
    assert "AI 生成" in ali[0].images[0].license_note
    assert "离线样例" in ali[0].adapter_note


def test_missing_is_empty_not_zero(tmp_path):
    path = tmp_path / "缺字段货盘.csv"
    headers = ["商品编码", "商品名称", "类目", "类目ID", "成本价", "重量(g)", "尺寸", "材质", "颜色", "主图"]
    rows = [
        ["MISS-1", "缺重量和尺寸的商品", "家居收纳/收纳箱", "home_storage", "0", "", "未知", "PP", "深灰", ""],
        ["MISS-2", "成本未知的商品", "家居收纳/收纳箱", "home_storage", "未知", "350", "40*30*25cm", "PP", "深灰", ""],
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)

    products = OwnSheetAdapter().fetch_many({"path": str(path)})
    assert len(products) == 2
    assert products[0].cost_cny is None
    assert products[0].weight_g is None
    assert products[0].dims is None
    assert {"cost_cny", "weight_g", "dims", "images"}.issubset(set(products[0].missing))
    assert products[1].cost_cny is None
    assert products[1].weight_g == 350
    assert products[1].dims == {"length_mm": 400, "width_mm": 300, "height_mm": 250}


def test_own_sheet_reads_xlsx_batch(tmp_path):
    from openpyxl import Workbook

    path = tmp_path / "自有货盘.xlsx"
    headers = ["商品编码", "商品名称", "类目", "类目ID", "成本价", "重量(g)", "尺寸", "材质", "颜色", "主图"]
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers)
    for index in range(20):
        sheet.append([f"XLSX-{index:03d}", f"测试货品 {index:03d}", "家居收纳/收纳箱", "home_storage",
                      "18.50", 500, "40*30*25cm", "PP", "深灰", ""])
    workbook.save(path)

    products = OwnSheetAdapter().fetch_many({"path": str(path)})
    assert len(products) == 20
    assert products[0].source_ref == "XLSX-000"
    assert products[0].cost_cny == "18.50"


def test_preview_then_commit_creates_100_products_fields_and_local_images(tmp_path):
    refs = build_fixtures(tmp_path)
    pairs = (("own", "own_sheet"), ("erp", "erp"), ("ali", "ali1688"))
    for key, name in pairs:
        preview = service.preview(name, refs[key], workspace_id="demo")
        assert preview["summary"]["create"] == preview["summary"]["total"]
        assert preview["summary"]["reject"] == 0

    summaries = {}
    for key, name in pairs:
        summaries[key] = service.commit(name, refs[key], workspace_id="demo", actor="test")["summary"]

    assert summaries["own"]["created"] == 34
    assert summaries["erp"]["created"] == 33
    assert summaries["ali"]["created"] == 33
    assert db.query_one("SELECT COUNT(*) AS n FROM products")["n"] == 100

    by_source = db.query("SELECT source_type, COUNT(*) AS n, SUM(is_test) AS tests FROM products GROUP BY source_type")
    assert {row["source_type"]: row["n"] for row in by_source} == {"own": 34, "erp": 33, "1688": 33}
    assert all(row["tests"] == row["n"] for row in by_source)

    fields = db.query("SELECT key, value, source, confidence FROM product_fields LIMIT 5")
    assert fields and all(row["source"] == "import" for row in fields)
    assert all(row["confidence"] is not None and 0 < row["confidence"] <= 1 for row in fields)

    media_count = db.query_one("SELECT COUNT(*) AS n FROM media_assets")["n"]
    assert media_count == 100
    files = list((settings.DATA_DIR / "uploads").rglob("*.jpg"))
    assert len(files) == 100
    assert db.query_one("SELECT COUNT(*) AS n FROM asset_lineage")["n"] == 100
    assert db.query_one("SELECT COUNT(*) AS n FROM events WHERE type='product.imported'")["n"] == 100


def test_reimport_skips_then_updates_and_dedupes_image(tmp_path):
    refs = build_fixtures(tmp_path)
    first = service.commit("own_sheet", refs["own"], workspace_id="demo", actor="test")["summary"]
    assert first["created"] == 34

    again = service.commit("own_sheet", refs["own"], workspace_id="demo", actor="test")["summary"]
    assert again["skipped"] == 34 and again["created"] == 0
    assert db.query_one("SELECT COUNT(*) AS n FROM products")["n"] == 34

    # 改一行成本：只更新这一条，图片 pHash 判重、不重复落盘
    rows = list(csv.reader((refs["root"] / "own_sheet.csv").open(encoding="utf-8-sig")))
    old_cost = rows[1][4]
    rows[1][4] = "19.90"
    with (refs["root"] / "own_sheet.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(rows)

    preview = service.preview("own_sheet", refs["own"], workspace_id="demo")
    assert preview["summary"]["update"] == 1
    assert preview["summary"]["skip"] == 33
    assert preview["rows"][0]["diff"][0]["key"] == "cost_cny"

    changed = service.commit("own_sheet", refs["own"], workspace_id="demo", actor="test")["summary"]
    assert changed["updated"] == 1 and changed["images_deduped"] == 1
    assert db.query_one("SELECT COUNT(*) AS n FROM products")["n"] == 34
    assert db.query_one("SELECT COUNT(*) AS n FROM media_assets")["n"] == 34
    assert len(list((settings.DATA_DIR / "uploads").rglob("*.jpg"))) == 34
    assert db.query_one("SELECT COUNT(*) AS n FROM events WHERE type='product.field_changed'")["n"] == 1

    # 改回原价，避免影响同目录其它观察
    rows[1][4] = old_cost


def test_manual_edit_blocks_reimport_until_overwrite(tmp_path):
    refs = build_fixtures(tmp_path)
    service.commit("own_sheet", refs["own"], workspace_id="demo", limit=5, actor="test")
    product = db.query_one("SELECT id, source_ref FROM products ORDER BY id LIMIT 1")
    from modules.m2_product import service as product_service

    product_service.update_product(
        int(product["id"]), patch={"cost_cny": "99.00"}, workspace_id="demo", actor="test", note="人工改价"
    )
    preview = service.preview("own_sheet", refs["own"], workspace_id="demo", limit=5)
    target = next(row for row in preview["rows"] if row["source_ref"] == product["source_ref"])
    assert target["action"] == "conflict"
    assert "人工" in target["reason"] and target["diff"][0]["manual"] is True

    commit = service.commit("own_sheet", refs["own"], workspace_id="demo", limit=5, actor="test")
    assert commit["summary"]["conflicts"] == 1
    assert db.query_one("SELECT cost_cny FROM products WHERE id = ?", (product["id"],))["cost_cny"] == "99.00"


def test_1688_image_search_returns_empty_and_erp_api_is_explicit(tmp_path):
    refs = build_fixtures(tmp_path)
    adapter = Ali1688Adapter()
    result = adapter.search_by_image(str(refs["image"]))
    assert result["available"] is False
    assert result["candidates"] == []
    assert "不造" in result["reason"]
    assert result["path_exists"] is True

    with pytest.raises(SourcingUnavailable) as excinfo:
        ErpAdapter().fetch_many({"mode": "api"})
    assert excinfo.value.code == "E_SRC_ERP_API"
    assert "授权" in excinfo.value.message
