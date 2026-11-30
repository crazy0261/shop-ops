"""TikTok 商城导入验收：链接解析、PDP 字段映射、缺项标注、幂等建档。

全部离线：用合成样例路由数据夹具（tests/fixtures/tts/pdp_router.json），
图片下载用假素材替身，不访问 TikTok、不写真实档案。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import settings
from core import db, workspace
from core.errors import BadRequest
from modules.m13_tts_import import importer, pdp

FIXTURE = Path(__file__).parent / "fixtures" / "tts" / "pdp_router.json"
URL = (
    "https://shop.tiktok.com/us/pdp/"
    "sample-candle-warmer-lamp/"
    "1234567890123456789?source=ecommerce_mall"
)
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _router() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _draft() -> dict:
    source = pdp.parse_url(URL)
    return pdp.build_draft(_router(), source)


def test_parse_url_keeps_region_and_product_id_and_drops_query():
    source = pdp.parse_url(URL)
    assert source["region"] == "us"
    assert source["product_id"] == "1234567890123456789"
    assert "?" not in source["url"]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "https://shop.tiktok.com/us",
        "https://shop.tiktok.com/us/store/sample-shop/1000000000000000000",
        "https://example.com/us/pdp/x-1234567890123456789",
        "ftp://shop.tiktok.com/us/pdp/x-1234567890123456789",
    ],
)
def test_parse_url_rejects_non_pdp_links(bad: str):
    with pytest.raises(BadRequest):
        pdp.parse_url(bad)


def test_extract_router_data_rejects_page_without_goods_block():
    with pytest.raises(BadRequest):
        pdp.extract_router_data("<html><body>verify</body></html>")


def test_build_draft_maps_real_fields_and_marks_missing():
    draft = _draft()
    assert "Candle Warmer Lamp" in draft["title"]
    assert draft["price"]["min"] == "19.99"
    assert draft["price"]["max"] == "29.99"
    assert draft["price"]["currency"] == "USD"
    assert draft["category_path"] == "Home Supplies > Home Decor > Candle Holders"
    assert draft["counts"]["skus"] == 12
    assert draft["counts"]["images"] == 14
    assert draft["shop"]["name"] == "示例店铺 Sample Shop"
    assert draft["weight_g"] is None and draft["dims"] is None

    keys = {row["key"]: row for row in draft["fields"]}
    assert keys["title"]["source"] == "tiktok_pdp"
    assert keys["price_min"]["value"] == "19.99"
    assert keys["sold_count"]["value"] == "320"
    assert keys["material"]["value"] == "Metal,Plastic"
    assert json.loads(keys["title"]["evidence"])["json_path"].endswith(".product_info.title")

    # 页面没给的，一律进 missing，不补 0 也不补行业均值
    assert {"cost_cny", "weight_g", "dims", "category_id", "color"}.issubset(set(draft["missing"]))


def test_imperial_weight_and_dims_parse_only_with_units():
    assert pdp._parse_imperial_weight("1.2 kg") == 1200
    assert pdp._parse_imperial_weight("12 oz") == 340
    assert pdp._parse_imperial_weight("350g") == 350
    assert pdp._parse_imperial_weight("no idea") is None
    dims = pdp._parse_imperial_dims("4.5 x 4.5 x 8.5 inches")
    assert dims and dims["height_mm"] == pytest.approx(215.9, abs=0.2)
    assert pdp._parse_imperial_dims("two by three") is None


def test_commit_creates_real_archive_once(monkeypatch, tmp_path):
    monkeypatch.setattr(importer.media, "store_asset", _fake_store)
    draft = _draft()
    ws = workspace.resolve_workspace()
    result = importer.commit(draft, workspace_id=ws)

    assert result["created"] is True
    product = db.query_one(
        "SELECT id, source_type, source_ref, status, is_test, title_en, tiktok_category_id, weight_g "
        "FROM products WHERE id = ?",
        (result["product_id"],),
    )
    assert product["source_type"] == "tiktok_shop"
    assert product["source_ref"] == "1234567890123456789"
    assert product["status"] == "draft"
    assert product["is_test"] == 0, "导入档案不能标成演示数据"
    assert product["title_en"]
    assert product["tiktok_category_id"] == "1828368"
    assert product["weight_g"] is None

    fields = db.query("SELECT key, value, source, is_test FROM product_fields WHERE product_id = ?", (result["product_id"],))
    assert len(fields) == len(draft["fields"])
    assert all(row["source"] == "tiktok_pdp" and row["is_test"] == 0 for row in fields)
    variants = db.query("SELECT variant_name, stock, price FROM product_variants WHERE product_id = ?", (result["product_id"],))
    assert len(variants) == 12
    assert variants[0]["variant_name"].startswith("Color:")
    images = db.query("SELECT role, local_path FROM product_images WHERE product_id = ?", (result["product_id"],))
    assert len(images) == 14
    assert images[0]["role"] == "main"
    assert sum(1 for row in images if row["role"] == "detail") == 5

    # 同一商品 ID 再点一次：不建第二条
    again = importer.commit(draft, workspace_id=ws)
    assert again["already"] is True and again["product_id"] == result["product_id"]
    assert db.query_one("SELECT COUNT(*) AS n FROM products WHERE source_type = 'tiktok_shop'")["n"] == 1


def _fake_store(**kwargs):
    """替身：只落一张占位 PNG，不联网；其余行为与真实 store_asset 对齐。"""
    folder = Path(settings.DATA_DIR) / "uploads" / str(kwargs["product_id"])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"fake_{len(list(folder.glob('fake_*.png')))}.png"
    path.write_bytes(PNG)
    return {"asset": {"id": 0, "path": str(path)}, "deduped": False, "phash": "ph:fake", "stored_path": str(path)}
