"""G1 v2 验收：1688 选品台四入口、候选池全字段、供应商缺项、通用适配器、商品档案证据。

只跑离线夹具，不访问真实 1688/ERP；缺字段一律 NULL，不补默认值。
"""

from __future__ import annotations

import csv
import json
from io import BytesIO
from pathlib import Path

import pytest

from config import settings
from core import db
from core.errors import BadRequest
from modules.m1_sourcing import fixtures, offers
from modules.m1_sourcing.adapters import ADAPTERS
from modules.m1_sourcing.adapters.base import SOURCE_TYPES


@pytest.fixture()
def bundle(tmp_path: Path) -> dict:
    root = tmp_path / "fixtures"
    info = fixtures.build(root)
    return {
        "root": root,
        "info": info,
        "own": {"path": str(root / "own_sheet.csv")},
        "erp": {"path": str(root / "erp_export.csv")},
        "ali": {"mode": "fixture", "fixture_file": str(root / "ali1688_snapshot.json")},
    }


def _ali_ref(bundle: dict, **extra) -> dict:
    return {**bundle["ali"], **extra}


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)
    return path


def test_adapters_cover_four_source_types_and_names():
    assert {"1688", "pod", "manual", "erp"}.issubset(set(SOURCE_TYPES))
    assert {"ali1688", "pod_sheet", "manual", "erp", "own_sheet"}.issubset(set(ADAPTERS))
    assert ADAPTERS["pod_sheet"].source_type == "pod"
    assert ADAPTERS["manual"].source_type == "manual"


def test_ali_link_single_then_bulk(bundle):
    single = offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=100)
    assert single["summary"]["total"] == 1
    assert single["summary"]["created"] == 1
    assert single["summary"]["rejected"] == 0
    assert single["rows"][0]["offer_id"] == "68000000068"

    bulk = offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068", "68000000069", "68000000070"]), limit=100)
    assert bulk["summary"]["total"] == 3
    # 同一条再次采集且内容没变化时按 skipped 记账，不重复覆盖
    assert bulk["summary"]["updated"] + bulk["summary"]["skipped"] == 1
    assert bulk["summary"]["created"] == 2
    assert offers.get_offer("68000000070")["status"] == "candidate"


def test_keyword_snapshot_has_collect_time_and_mode(bundle):
    result = offers.collect("ali1688", _ali_ref(bundle, keyword="宠物窝", limit=3), limit=3)
    assert result["summary"]["total"] == 3
    assert result["summary"]["created"] == 3
    assert result["mode"] == "snapshot"
    rows = offers.list_offers(limit=10)["rows"]
    assert len(rows) == 3
    assert all(row["source_mode"] == "snapshot" for row in rows)
    assert all(row["collected_at"] and row["collected_at"] != "2026-11-24T01:00:00+08:00" for row in rows)


def test_favorites_dedupe_by_offer_id_not_title(bundle):
    result = offers.collect(
        "ali1688",
        _ali_ref(bundle, favorites=["68000000068", "68000000068", "68000000069"]),
        limit=100,
    )
    # 适配器在入口处已按 offer_id 去重，重复项不占批次 total
    assert result["summary"]["total"] == 2
    assert result["summary"]["conflict"] == 0
    assert len(offers.list_offers(limit=100)["rows"]) == 2


def test_csv_import_records_batch_and_full_offer_fields(bundle):
    result = offers.collect("own_sheet", bundle["own"], limit=100)
    assert result["summary"]["total"] == 34
    assert result["summary"]["created"] == 34
    batch = offers.list_batches(limit=5)[0]
    assert batch["adapter"] == "own_sheet"
    assert batch["total"] == 34
    assert batch["skipped"] == 0 and batch["conflict"] == 0
    assert isinstance(batch["missing"], dict) and len(batch["missing"]) == 34

    row = offers.list_offers(limit=1)["rows"][0]
    assert row["source_type"] == "own"
    assert row["price_ladder"] and len(row["price_ladder"]) >= 2
    assert row["moq"] is not None
    assert row["stock"] is not None
    assert isinstance(row["freight_json"], dict)
    assert row["status"] == "candidate"


def test_xlsx_upload_then_manual_adapter(client):
    from openpyxl import Workbook

    headers = ["商品编码", "商品名称", "类目", "类目ID", "成本价", "重量(g)", "尺寸", "材质", "颜色",
               "主图", "供应商ID", "供应商名称", "阶梯价", "起批量", "库存", "运费JSON", "商品链接"]
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for index in range(3):
        ws.append([f"UP-{index:03d}", f"上传测试商品 {index}", "家居收纳/收纳箱", "home_storage",
                   "12.80", 680, "40*30*25cm", "PP", "米白", "",
                   "SUP-UP", "上传测试供应商", "1-9:12.80;10-99:11.50", "2", "100",
                   '{"first_fee":"6.00"}', ""])
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    uploaded = client.post("/api/v1/m1/upload", data={"file": (buf, "上传货盘.xlsx")}, content_type="multipart/form-data")
    body = uploaded.get_json()
    assert body["ok"] is True, body
    path = body["data"]["path"]
    assert path.startswith("data/uploads/imports/") or path.startswith("/")

    collected = client.post("/api/v1/m1/offers/collect", json={"adapter": "manual", "ref": {"path": path}, "limit": 100})
    payload = collected.get_json()
    assert payload["ok"] is True, payload
    assert payload["data"]["summary"]["created"] == 3
    rows = offers.list_offers(limit=10)["rows"]
    assert {row["source_type"] for row in rows} == {"manual"}
    assert all(row["offer_id"].startswith("UP-") for row in rows)


def test_pod_adapter_adds_source_without_main_flow_change(tmp_path):
    path = tmp_path / "pod.csv"
    _write_csv(path, ["设计ID", "商品名称", "类目", "类目ID", "成本价", "重量(g)", "尺寸", "供应商ID", "供应商名称"], [
        ["POD-001", "定制印花T恤 白", "服饰/POD", "pod_apparel", "28.00", 220, "30*20*5cm", "SUP-POD", "POD 供应商"],
    ])
    result = offers.collect("pod_sheet", {"path": str(path)}, limit=10)
    assert result["summary"]["created"] == 1
    row = offers.list_offers(limit=1)["rows"][0]
    assert row["source_type"] == "pod"
    assert row["adapter"] == "pod_sheet"
    assert row["status"] == "candidate"


def test_price_ladder_is_tiered_not_single_price(bundle):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=10)
    row = offers.get_offer("68000000068")
    ladder = row["price_ladder"]
    assert len(ladder) >= 2
    assert ladder[0]["min_qty"] == 1 and ladder[0]["max_qty"] == 9
    assert ladder[-1]["max_qty"] is None
    assert row["price_min"] != row["price_max"]


def test_supplier_five_scores_stay_null(bundle):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=10)
    suppliers = offers.list_suppliers(limit=10)
    assert suppliers
    for supplier in suppliers:
        assert supplier["rating"] is None
        assert supplier["repeat_rate"] is None
        assert supplier["ship_48h"] is None
        assert supplier["dropship"] is None
        assert supplier["cross_border"] is None
        assert supplier["supplier_score"] is None
        assert len(supplier["missing_scores"]) == 5
        assert supplier["score"]["note"].startswith("五项评分全有才计算总分")


def test_supplier_score_only_when_all_five_present():
    from modules.m1_sourcing.offers import _supplier_score

    full = {"rating": 4.8, "repeat_rate": 0.32, "ship_48h": 1, "dropship": 1, "cross_border": 1}
    score, detail = _supplier_score(full)
    assert score is not None and 0 <= score <= 100
    assert json.loads(detail)["missing"] == []
    assert json.loads(detail)["score"] == score

    partial = dict(full, cross_border=None)
    score, detail = _supplier_score(partial)
    assert score is None
    assert json.loads(detail)["missing"] == ["cross_border"]


def test_offer_status_flow_and_invalid_status(bundle):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=10)
    for status in ("shortlisted", "picked", "rejected"):
        result = offers.set_offer_status("68000000068", status)
        assert result["status"] == status
    with pytest.raises(BadRequest):
        offers.set_offer_status("68000000068", "done")


def test_import_offer_writes_example_title_fields_evidence_images_variants(bundle):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=10)
    result = offers.import_offer("68000000068")
    assert result["summary"]["created"] + result["summary"]["updated"] == 1
    product = result["products"][0]
    detail = db.query_one("SELECT * FROM products WHERE id = ?", (product["product_id"],))
    assert detail["title"].startswith("示例 · ")
    assert "demo" not in detail["title"].casefold()
    assert detail["is_test"] == 1
    assert detail["status"] == "enriched"

    field = db.query_one(
        "SELECT value, source, confidence, evidence FROM product_fields WHERE product_id = ? AND key = 'cost_cny'",
        (product["product_id"],),
    )
    assert field["source"] == "1688"
    assert field["confidence"] is not None
    evidence = json.loads(field["evidence"])
    assert evidence["offer_id"] == "68000000068"
    assert evidence["adapter"] == "ali1688"

    assert db.query_one("SELECT COUNT(*) AS n FROM product_images WHERE product_id = ?", (product["product_id"],))["n"] == 1
    assert db.query_one("SELECT COUNT(*) AS n FROM product_variants WHERE product_id = ?", (product["product_id"],))["n"] == 1


def test_missing_fields_are_null_not_zero(tmp_path):
    path = _write_csv(tmp_path / "缺口.csv", ["商品编码", "商品名称", "类目", "类目ID", "成本价", "重量(g)", "尺寸", "主图"], [
        ["MISS-1", "缺失成本重量尺寸的商品", "家居收纳/收纳箱", "home_storage", "", "", "", ""],
    ])
    result = offers.collect("own_sheet", {"path": str(path)}, limit=10)
    assert result["summary"]["created"] == 1
    imported = offers.import_offer("MISS-1")
    product_id = imported["products"][0]["product_id"]
    for key in ("cost_cny", "weight_g", "dims"):
        field = db.query_one(
            "SELECT value, source, confidence FROM product_fields WHERE product_id = ? AND key = ?",
            (product_id, key),
        )
        assert field["value"] is None
        assert field["source"] == "missing"
        assert field["confidence"] is None
    detail = db.query_one("SELECT cost_cny, weight_g, dims_json FROM products WHERE id = ?", (product_id,))
    assert detail["cost_cny"] is None and detail["weight_g"] is None and detail["dims_json"] is None


def test_field_evidence_api_returns_single_field_and_offer(bundle, client):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=10)
    imported = offers.import_offer("68000000068")
    product_id = imported["products"][0]["product_id"]
    resp = client.get(f"/api/v1/m2/field_evidence?id={product_id}&key=cost_cny")
    body = resp.get_json()
    assert body["ok"] is True
    data = body["data"]
    assert data["key"] == "cost_cny"
    assert data["source"] == "1688"
    assert data["evidence"]["offer_id"] == "68000000068"
    assert data["offer"]["offer_id"] == "68000000068"
    assert isinstance(data["offer"]["price_ladder"], list) and len(data["offer"]["price_ladder"]) >= 2


def test_product_detail_api_has_images_variants_and_evidence(bundle, client):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=10)
    product_id = offers.import_offer("68000000068")["products"][0]["product_id"]
    body = client.get(f"/api/v1/m2/product?id={product_id}").get_json()
    assert body["ok"] is True
    data = body["data"]
    assert data["images"] and data["images"][0]["local_path"]
    assert data["variants"] and data["variants"][0]["variant_name"]
    assert data["fields"]["cost_cny"]["evidence"]["offer_id"] == "68000000068"
    assert data["title"].startswith("示例 · ")


def test_batches_api_exposes_batch_accounting(bundle, client):
    offers.collect("own_sheet", bundle["own"], limit=100)
    body = client.get("/api/v1/m1/batches?limit=5").get_json()
    assert body["ok"] is True
    rows = body["data"]
    assert rows
    for key in ("adapter", "mode", "total", "created", "updated", "skipped", "conflict", "rejected", "missing", "collected_at"):
        assert key in rows[0]
    assert rows[0]["missing"]


def test_offers_api_filter_by_status(bundle, client):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068", "68000000069"]), limit=10)
    offers.set_offer_status("68000000068", "shortlisted")
    body = client.get("/api/v1/m1/offers?status=shortlisted").get_json()
    assert body["ok"] is True
    assert body["data"]["total"] == 1
    assert body["data"]["rows"][0]["offer_id"] == "68000000068"


def test_bulk_import_endpoint(bundle, client):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068", "68000000069"]), limit=10)
    body = client.post("/api/v1/m1/offers/import", json={"offer_ids": ["68000000068", "68000000069"]}).get_json()
    assert body["ok"] is True
    assert body["data"]["summary"]["created"] + body["data"]["summary"]["updated"] == 2
    imported = client.get("/api/v1/m1/offers?status=imported").get_json()["data"]
    assert imported["total"] == 2


def test_product_archive_filter_and_completeness(bundle, client):
    offers.collect("ali1688", _ali_ref(bundle, urls=["68000000068"]), limit=10)
    offers.import_offer("68000000068")
    body = client.get("/api/v1/m2/products?source_type=1688&size=10").get_json()
    assert body["ok"] is True
    assert body["meta"]["total"] == 1
    row = body["data"][0]
    assert row["title"].startswith("示例 · ")
    assert row["completeness"]["score"] >= 80
    assert row["source_ref"] == "68000000068"


def test_frontend_code_has_no_forbidden_brand():
    paths = [
        Path("app/web/pages/货源接入.html"),
        Path("app/web/pages/货源接入.js"),
        Path("app/web/pages/商品档案.html"),
        Path("app/web/pages/商品详情.html"),
    ]
    # 用码点/拼接构造，避免测试源码本身携带品牌字样
    forbidden = ("\u96c5\u56fe", "y" + "atu", "g" + "iga", "g" + "ija")
    for path in paths:
        text = path.read_text(encoding="utf-8").casefold()
        assert not any(token in text for token in forbidden), path
