"""W6 v2 验收：payload/readiness/tiktok_product_id/listing_events，独立编辑页 API 与防绕过。"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from config import settings
from core import db, workspace
from modules.m2_product.selection import demo_seed
from modules.m2_product.selection.demo_seed import write_placeholder_png
from modules.m3_listing import store


@pytest.fixture()
def prepared():
    ws = "w6v2_" + uuid.uuid4().hex[:10]
    workspace.ensure_workspace(ws, "W6 v2 测试", is_test=True)
    store.ensure_schema()  # demo_seed 会删表重建，先把 m3 表补齐，避免夹具顺序问题
    db.execute("DELETE FROM listing_events WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM tiktok_products WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM m3_listing_images WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM m3_listing_submissions WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM tiktok_categories WHERE workspace_id = ?", (ws,))
    demo_seed.seed(ws, reset=True, images=False)
    product = db.query_one(
        "SELECT id FROM products WHERE workspace_id = ? AND category_id = 'kitchen' AND cost_cny IS NOT NULL", (ws,)
    )
    assert product
    pid = product["id"]
    paths = []
    for label in ("main", "detail"):
        path = settings.DATA_DIR / "uploads" / ws / f"p{pid}-{label}.png"
        write_placeholder_png(path, 600, bytes((201, 166, 107)), bytes((247, 245, 240)),
                              bytes((22, 40, 60)), 200 if label == "main" else 120)
        asset_id = db.execute(
            "INSERT INTO media_assets (workspace_id, product_id, kind, path, phash, origin, license_note, is_test, "
            "created_at, status, width, height, sort) VALUES (?, ?, 'image', ?, ?, 'generated', ?, 1, ?, 'source', 600, 600, ?)",
            (ws, pid, str(path), f"test-{pid}-{label}", "W6 测试占位图，无商品内容", db.now_iso(), 0 if label == "main" else 1),
        )
        paths.append(asset_id)
    yield {"ws": ws, "pid": pid, "assets": paths}
    db.execute("DELETE FROM listing_events WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM tiktok_products WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM m3_listing_images WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM m3_listing_submissions WHERE workspace_id = ?", (ws,))


def _generate(client, prep):
    resp = client.post(f"/api/v1/m3/listing_generate?workspace_id={prep['ws']}", json={"product_id": prep["pid"]})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["ok"], body
    return body["data"]


def _ready(client, prep, lid):
    resp = client.post(f"/api/v1/m3/listing_precheck?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()["data"]
    assert body["readiness"]["ready"], body["readiness"]
    resp = client.post(f"/api/v1/m3/listing_ready?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["data"]["status"] == "ready"


def test_full_sandbox_flow_writes_payload_events_tiktok_product(client, prepared):
    prep = prepared
    listing = _generate(client, prep)
    lid = listing["id"]
    assert listing["payload"]["title"]
    _ready(client, prep, lid)
    resp = client.post(f"/api/v1/m3/listing_images_upload?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["data"]["uploaded"] == 2
    resp = client.post(f"/api/v1/m3/listing_submit?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["data"]["status"] == "submitted"
    ref = resp.get_json()["data"]["platform_ref"]
    assert ref.startswith("SBX-P-")
    resp = client.post(f"/api/v1/m3/listing_sync?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    live = resp.get_json()["data"]
    assert live["status"] == "live"
    assert live["tiktok_product_id"].startswith("SBX-TP-")
    row = db.query_one("SELECT payload_json, tiktok_product_id FROM listings WHERE workspace_id = ? AND id = ?",
                       (prep["ws"], lid))
    assert json.loads(row["payload_json"])["category"]["key"] == "kitchen"
    assert row["tiktok_product_id"] == live["tiktok_product_id"]
    assert db.query_one("SELECT id FROM tiktok_products WHERE workspace_id = ? AND product_id = ?",
                        (prep["ws"], prep["pid"]))
    events = [x["event"] for x in store.list_events(lid, prep["ws"])]
    for required in ("drafted", "precheck_passed", "ready", "images_uploaded", "submitted", "live"):
        assert required in events
    resp = client.post(f"/api/v1/m3/listing_pause?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 200
    assert resp.get_json()["data"]["status"] == "paused"
    assert "paused" in [x["event"] for x in store.list_events(lid, prep["ws"])]


def test_editor_update_keeps_payload_and_category_tree(client, prepared):
    prep = prepared
    listing = _generate(client, prep)
    lid = listing["id"]
    resp = client.post(f"/api/v1/m3/listing_update?workspace_id={prep['ws']}", json={
        "listing_id": lid,
        "title": "Manual Garlic Chopper with Pull Cord for Small Kitchens",
        "brand": "No Brand",
        "keywords": ["garlic chopper", "manual chopper"],
        "category_key": "kitchen",
        "sku": "EDIT-SKU-001",
        "price": "18.99",
        "stock": 77,
        "attributes": {"material": "ABS", "color": "white", "dimensions": "4.7 x 3.1 x 3.1 in"},
        "asset_ids": prep["assets"],
    })
    assert resp.status_code == 200, resp.get_data(as_text=True)
    updated = resp.get_json()["data"]
    assert updated["status"] == "draft"
    payload = updated["payload"]
    assert payload["price"]["amount"] == "18.99"
    assert payload["stock"] == 77
    assert payload["sku"] == "EDIT-SKU-001"
    assert payload["brand"] == "No Brand"
    assert payload["category"]["key"] == "kitchen"
    assert len(payload["asset_ids"]) == 2


def test_readiness_lists_missing_and_blocks_ready_submit(client, prepared):
    prep = prepared
    listing = _generate(client, prep)
    lid = listing["id"]
    resp = client.post(f"/api/v1/m3/listing_update?workspace_id={prep['ws']}", json={
        "listing_id": lid, "price": "0", "stock": 0, "asset_ids": [], "attributes": {},
    })
    assert resp.status_code == 200
    resp = client.post(f"/api/v1/m3/listing_precheck?workspace_id={prep['ws']}", json={"listing_id": lid})
    result = resp.get_json()["data"]
    assert result["readiness"]["ready"] is False
    codes = {x["code"] for x in result["readiness"]["missing"]}
    assert {"PRE_IMAGE_COUNT", "PRE_PRICE", "PRE_STOCK", "PRE_ATTR_SOURCE"} & codes
    resp = client.post(f"/api/v1/m3/listing_ready?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "E_LISTING_PRECHECK_FAILED"
    resp = client.post(f"/api/v1/m3/listing_submit?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "E_LISTING_STATE"
    assert db.query_one("SELECT status FROM listings WHERE id = ?", (lid,))["status"] == "precheck"


def test_category_must_be_tree_leaf_not_free_text(client, prepared):
    prep = prepared
    listing = _generate(client, prep)
    resp = client.post(f"/api/v1/m3/listing_update?workspace_id={prep['ws']}", json={
        "listing_id": listing["id"], "category_key": "Home & Kitchen > Anything I Type",
    })
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "E_CATEGORY_INVALID"


def test_chinese_title_is_blocked_before_listing_is_created(client, prepared):
    prep = prepared
    db.execute("DELETE FROM product_fields WHERE workspace_id = ? AND product_id = ? AND key = 'title_en'",
               (prep["ws"], prep["pid"]))
    before = db.query_one("SELECT COUNT(*) AS n FROM listings WHERE workspace_id = ?", (prep["ws"],))["n"]
    resp = client.post(f"/api/v1/m3/listing_generate?workspace_id={prep['ws']}", json={"product_id": prep["pid"]})
    assert resp.status_code == 400
    error = resp.get_json()["error"]
    assert error["code"] == "E_LISTING_GUARD_BLOCKED"
    assert "E_LISTING_LANG_SCRIPT" in json.dumps(error, ensure_ascii=False)
    after = db.query_one("SELECT COUNT(*) AS n FROM listings WHERE workspace_id = ?", (prep["ws"],))["n"]
    assert after == before


def test_change_after_ready_is_blocked_by_submit_recheck(client, prepared):
    prep = prepared
    listing = _generate(client, prep)
    lid = listing["id"]
    _ready(client, prep, lid)
    db.execute("UPDATE listings SET title = ?, updated_at = ? WHERE id = ?",
               ("Best Seller Pet Brush 100% Guaranteed", db.now_iso(), lid))
    resp = client.post(f"/api/v1/m3/listing_submit?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "E_LISTING_PRECHECK_FAILED"
    assert db.query_one("SELECT status FROM listings WHERE id = ?", (lid,))["status"] == "ready"
    events = store.list_events(lid, prep["ws"])
    assert any(x["event"] == "precheck_failed" and (x.get("detail") or {}).get("stage") == "submit_recheck"
               for x in events)


def test_publish_queue_approve_step_and_counts(client, prepared):
    """商品档案确认 → 队列 → 一条一条传（沙箱一步到 live）。"""
    prep = prepared
    resp = client.post(f"/api/v1/m3/publish_queue_approve?workspace_id={prep['ws']}", json={"product_id": prep["pid"]})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()["data"]
    assert body["blocked"] is False, body
    lid = body["listing"]["id"]
    assert body["listing"]["status"] == "ready"

    rows = client.get(f"/api/v1/m3/publish_queue?workspace_id={prep['ws']}").get_json()
    assert rows["meta"]["counts"]["queue"] == 1
    assert any(r["id"] == lid and r["status"] == "ready" for r in rows["data"])

    step = client.post(f"/api/v1/m3/publish_queue_step?workspace_id={prep['ws']}", json={})
    assert step.status_code == 200, step.get_data(as_text=True)
    data = step.get_json()["data"]
    assert data["done"] is True
    assert data["listing"]["status"] == "live"
    assert data["remaining"] == 0

    rows = client.get(f"/api/v1/m3/publish_queue?workspace_id={prep['ws']}").get_json()["meta"]["counts"]
    assert rows["live"] >= 1 and rows["queue"] == 0


def test_publish_queue_approve_blocks_without_image(client, prepared):
    prep = prepared
    other = db.query_one(
        "SELECT id FROM products WHERE workspace_id = ? AND id != ? AND status != 'archived' ORDER BY id LIMIT 1",
        (prep["ws"], prep["pid"]),
    )
    assert other
    resp = client.post(f"/api/v1/m3/publish_queue_approve?workspace_id={prep['ws']}", json={"product_id": other["id"]})
    assert resp.status_code == 200
    body = resp.get_json()["data"]
    assert body["blocked"] is True
    labels = " ".join(str(x.get("label") or x.get("code")) for x in body["missing"])
    assert "主图" in labels or "图片" in labels, labels


def test_publish_queue_remove_returns_to_paused(client, prepared):
    prep = prepared
    body = client.post(f"/api/v1/m3/publish_queue_approve?workspace_id={prep['ws']}", json={"product_id": prep["pid"]}).get_json()["data"]
    lid = body["listing"]["id"]
    removed = client.post(f"/api/v1/m3/publish_queue_remove?workspace_id={prep['ws']}", json={"listing_id": lid})
    assert removed.status_code == 200, removed.get_data(as_text=True)
    assert removed.get_json()["data"]["listing"]["status"] == "paused"
    counts = client.get(f"/api/v1/m3/publish_queue?workspace_id={prep['ws']}").get_json()["meta"]["counts"]
    assert counts["queue"] == 0
