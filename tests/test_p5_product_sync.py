"""美图工作室 ← 商品档案：一键同步（P5）。

覆盖真实商品（is_test=0）在美图工作室可见、同步包只带档案原文、
缺失字段不编造、图片可从 data/uploads 读取，以及同步事件留痕。
"""

from __future__ import annotations

import pytest

from core import db
from modules.m4_image import media
from modules.m5_studio import schema, studio

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture(autouse=True)
def clean_p5():
    schema.ensure()
    for table in ("image_batches", "image_generations", "image_edits",
                  "image_publications", "image_sets", "image_set_assets"):
        db.execute(f"DELETE FROM {table}")
    yield


def _seed_real_product(*, with_price=True) -> int:
    now = db.now_iso()
    db.execute(
        "INSERT INTO products (workspace_id, title, status, is_test, completeness, created_at, updated_at) "
        "VALUES ('demo', ?, 'draft', 0, 40, ?, ?)",
        ("Automatic Candle Warmer Lamp", now, now),
    )
    pid = int(db.query_one("SELECT MAX(id) AS id FROM products")["id"])
    fields = {
        "title": "Automatic Candle Warmer Lamp",
        "category_path": "Home Supplies > Home Decor > Candle Holders",
        "material": "Wood,Glass,Metal",
        "style": "Glam,Elegant",
        "official_sellpoints": "Timer auto-off\nFlame-free scent melting\nDimmable 4 levels",
        "feature": "Automatic power off,Timer,Dimmable",
    }
    if with_price:
        fields.update({"price_min": "21.18", "price_max": "37.69", "currency": "USD"})
    for key, value in fields.items():
        db.execute(
            "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at, is_test) "
            "VALUES ('demo', ?, ?, ?, 'tiktok_page', 0.9, ?, 0)",
            (pid, key, value, now),
        )
    for index in range(2):
        saved = media.save_bytes(
            workspace_id="demo", product_id=pid, kind="image_source",
            filename=f"real-{index}.png", data=PNG, origin="tiktok",
            license_note="档案导入", is_test=False,
        )
        db.execute("UPDATE media_assets SET width=1, height=1, status='source' WHERE id=?", (saved["asset_id"],))
    return pid


def test_real_product_is_visible_in_studio_catalog():
    pid = _seed_real_product()
    catalog = studio.list_products(ws="demo")
    item = next(p for p in catalog["products"] if p["id"] == pid)
    assert item["is_test"] in (0, False)
    assert item["image_count"] == 2
    assert item["cover_url"]
    assert item["completeness"] >= 40


def test_product_brief_copies_only_archive_facts():
    pid = _seed_real_product()
    brief = studio.product_brief(pid, ws="demo")
    assert brief["product_id"] == pid
    assert brief["counts"]["images"] == 2
    assert brief["counts"]["facts"] >= 4
    assert any(f["key"] == "material" and "Wood" in f["value"] for f in brief["facts"])
    assert any("auto-off" in p["text"] for p in brief["selling_points"])
    # 档案没有尺寸/容量/颜色：必须列出来，且提示词里不能出现编造值
    labels = {m["label"] for m in brief["missing"]}
    assert {"尺寸", "容量", "颜色"}.issubset(labels)
    assert "尺寸" in brief["prompt_block"]
    assert "档案事实（原文来自商品档案，禁止改写或补编）：" in brief["prompt_block"]
    assert "\n类目：" not in brief["prompt_block"]  # category_path 已在事实里，不重复写一行
    assert "25 cm" not in brief["prompt_block"] and "cm" not in brief["prompt_block"]
    assert brief["readiness"]["can_generate"] is True


def test_product_sync_emits_event_and_api_serves_upload_asset(client):
    pid = _seed_real_product()
    out = studio.sync_product({"product_id": pid, "target": "product-kit"}, ws="demo")
    assert out["target"] == "product-kit"
    event = db.query_one(
        "SELECT * FROM events WHERE workspace_id='demo' AND type='studio.product_sync' AND ref_id=? "
        "ORDER BY id DESC LIMIT 1",
        (str(pid),),
    )
    assert event and event["payload_json"].find("product-kit") >= 0

    resp = client.get(f"/api/v1/m5/studio/products?q={pid}", headers={"X-Workspace-Id": "demo"})
    assert resp.status_code == 200
    data = resp.get_json()["data"]["products"]
    assert any(p["id"] == pid for p in data)

    resp = client.post("/api/v1/m5/studio/product_sync",
                       json={"product_id": pid, "target": "detail-page"},
                       headers={"X-Workspace-Id": "demo"})
    assert resp.status_code == 200
    assert resp.get_json()["data"]["counts"]["images"] == 2

    first = out["images"][0]
    resp = client.get(f"/api/v1/m5/asset_file?id={first['asset_id']}")
    assert resp.status_code == 200
    assert resp.data == PNG


def test_product_brief_rejects_unknown_product():
    _seed_real_product()
    with pytest.raises(Exception) as exc:
        studio.product_brief(99999, ws="demo")
    assert getattr(exc.value, "code", "") == "E_NOT_FOUND"
