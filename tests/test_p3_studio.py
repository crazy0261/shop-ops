"""P3 参考库 + 图片工作台测试（≥23 条）。

不碰 live data/workbench.db；conftest 已切临时库、强制 mock。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import settings
from core import db
from modules.m4_image import media, phash
from modules.m5_studio import reference, schema, studio

P3_TABLES = (
    "image_style_threads", "image_qa", "image_prompt_versions",
    "reference_collections", "reference_items", "reference_snapshots",
    "image_batches", "image_generations", "image_edits", "image_publications",
    "image_sets", "image_set_assets",
)


@pytest.fixture(autouse=True)
def clean_p3():
    schema.ensure()
    for table in P3_TABLES:
        db.execute(f"DELETE FROM {table}")
    yield
    for table in P3_TABLES:
        db.execute(f"DELETE FROM {table}")


def _seed_product(title="示例折叠收纳箱 30L 米白", with_dims=True) -> dict:
    now = db.now_iso()
    db.execute(
        "INSERT INTO products (workspace_id, title, status, is_test, created_at, updated_at) VALUES ('demo', ?, 'ready', 1, ?, ?)",
        (title, now, now),
    )
    pid = int(db.query_one("SELECT MAX(id) AS id FROM products")["id"])
    fields = [("title", title), ("material", "PP"), ("color", "米白")]
    if with_dims:
        fields.append(("dims", '{"length_mm":400,"width_mm":300,"height_mm":250}'))
    for key, value in fields:
        db.execute(
            "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at, is_test) "
            "VALUES ('demo', ?, ?, ?, 'manual', 0.95, ?, 1)",
            (pid, key, value, now),
        )
    db.execute(
        "INSERT INTO accounts (workspace_id, platform, handle, label, status, is_test, updated_at) "
        "VALUES ('demo', 'instagram', 'demo_ig_01', 'Demo IG', 'active', 1, ?)",
        (now,),
    )
    return {"product_id": pid, "account": "demo_ig_01", "updated_at": now}


def _seed_reference(post_id="IG_P3_001", bytes_data=None, rights="reference_only", caption=None, aspect_ratio="4:5"):
    ws = "demo"
    cid = reference.create_collection({"name": f"测试集 {post_id}", "keyword": "home organization"}, ws=ws)["id"]
    data = bytes_data or phash.demo_png(120, 150, "gradient", 12)
    path = media.media_root() / ws / "reference" / f"{post_id}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    item = reference._ingest_item({
        "post_id": post_id, "shortcode": post_id,
        "post_url": f"https://www.instagram.com/p/{post_id}/",
        "account_handle": "home_account", "caption": caption or "home organization storage shelf",
        "media_type": "image", "aspect_ratio": aspect_ratio,
        "like_count": 120, "comment_count": 8, "save_count": 30, "share_count": 4,
        "posted_at": "2025-01-02T10:00:00+00:00", "local_path": str(path),
        "rights_status": rights,
    }, ws=ws, collection_id=cid, download=False, source="test")
    return {"item": item, "collection_id": cid, "path": path}


def _seed_asset(pid: int, name: str = "seed.png") -> int:
    data = phash.demo_png(128, 128, "checker", 7)
    saved = media.save_bytes(
        workspace_id="demo", product_id=pid, kind="image", filename=name, data=data,
        origin="generated", license_note="测试生成图；仅测试库，不冒充真实商品图。",
        phash_value=phash.phash_bytes(data),
    )
    db.execute(
        "UPDATE media_assets SET status='qa_pending', ai_disclosed=1, rights_status='unknown', updated_at=? WHERE id=?",
        (db.now_iso(), saved["asset_id"]),
    )
    return int(saved["asset_id"])


def _qa_pass(asset_id: int, reviewer="测试复核人"):
    return studio.submit_qa({
        "asset_id": asset_id, "reviewer": reviewer,
        "checks": {k: True for k in studio.QA_KEYS},
    }, ws="demo")


def _prepare_bases(p3, count=3) -> list[str]:
    seed = studio.seed_demo_bases({"product_id": p3["product_id"]}, ws="demo")
    return [f"asset:{i}" for i in seed["asset_ids"][:count]]


def _bind(p3):
    return studio.bind_conversation({
        "product_id": p3["product_id"], "account_handle": p3["account"],
        "conversation_id": "conv-test-1",
    }, ws="demo")


# ---------------------------------------------------------------- schema / reference

def test_schema_idempotent_and_p3_columns_exist():
    schema.ensure(); schema.ensure()
    names = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"image_style_threads", "image_qa", "image_prompt_versions"}.issubset(names)
    batch_cols = {r["name"] for r in db.query("PRAGMA table_info(image_batches)")}
    assert {"thread_id", "failed", "base_keys_json", "style_json", "prompt_version_id"}.issubset(batch_cols)
    item_cols = {r["name"] for r in db.query("PRAGMA table_info(reference_items)")}
    assert {"media_asset_id", "duplicate_of_item_id", "duplicate_distance", "source_meta_json"}.issubset(item_cols)
    media_cols = {r["name"] for r in db.query("PRAGMA table_info(media_assets)")}
    assert {"rights_status", "source_item_id", "generation_id", "edit_id"}.issubset(media_cols)


def test_reference_import_materializes_real_sample_and_asset():
    out = _seed_reference()
    item = out["item"]
    assert item["post_id"] == "IG_P3_001"
    assert item["rights_status"] == "reference_only"
    assert item["aspect_label"] == "4:5"
    assert item["width"] == 120 and item["height"] == 150
    assert Path(item["local_path"]).exists()
    asset = db.query_one("SELECT * FROM media_assets WHERE id=?", (item["media_asset_id"],))
    assert asset["origin"] == "instagram"
    assert asset["status"] == "source"


def test_import_batch_creates_collection_and_items_with_int_collection_id():
    result = reference.import_batch({
        "collection_name": "批量导入测试",
        "keyword": "storage",
        "source": "test",
        "download_images": False,
        "default_rights_status": "reference_only",
        "items": [
            {"post_id": "IG_BATCH_1", "post_url": "https://www.instagram.com/p/IG_BATCH_1/", "account_handle": "a"},
            {"post_id": "IG_BATCH_2", "post_url": "https://www.instagram.com/p/IG_BATCH_2/", "account_handle": "b"},
        ],
    }, ws="demo")
    assert result["total"] == 2 and result["ok"] == 2 and result["failed"] == 0
    assert isinstance(result["collection_id"], int)
    collection = reference.get_collection(result["collection_id"], ws="demo")
    assert collection["import_total"] == 2
    assert collection["status"] == "done"
    assert db.query_one("SELECT COUNT(*) AS n FROM reference_items WHERE collection_id=?", (result["collection_id"],))["n"] == 2


def test_reference_stats_aggregate_aspect_labels():
    _seed_reference("IG_ASPECT_1", bytes_data=phash.demo_png(100, 125))
    _seed_reference("IG_ASPECT_2", bytes_data=phash.demo_png(100, 125))
    _seed_reference("IG_ASPECT_3", bytes_data=phash.demo_png(110, 110), aspect_ratio="1:1")
    meta = reference.reference_meta(ws="demo")
    assert meta["aspect_ratios"]["4:5"] == 2
    assert meta["aspect_ratios"]["1:1"] == 1
    assert sum(meta["aspect_ratios"].values()) == meta["items"] == 3


def test_reference_same_post_only_appends_snapshot():
    out = _seed_reference()
    item_id = out["item"]["id"]
    reference._ingest_item({
        **out["item"], "post_id": "IG_P3_001", "shortcode": "IG_P3_001",
        "like_count": 999, "comment_count": 77,
        "local_path": str(out["path"]), "query": "second_capture",
    }, ws="demo", collection_id=out["collection_id"], download=False, source="second")
    assert db.query_one("SELECT COUNT(*) AS n FROM reference_items WHERE post_id='IG_P3_001'")["n"] == 1
    snaps = db.query("SELECT * FROM reference_snapshots WHERE item_id=? ORDER BY id", (item_id,))
    assert len(snaps) == 2
    assert snaps[0]["like_count"] == 120 and snaps[1]["like_count"] == 999
    item = reference.get_item(item_id, ws="demo")
    assert item["like_count"] == 120


def test_reference_phash_duplicate_reuses_single_original_file():
    data = phash.demo_png(90, 120, "gradient", 15)
    first = _seed_reference("IG_P3_DUP_A", bytes_data=data)
    second = _seed_reference("IG_P3_DUP_B", bytes_data=data)
    assert second["item"]["duplicate_of_item_id"] == first["item"]["id"]
    assert second["item"]["local_path"] == first["item"]["local_path"]
    paths = {r["local_path"] for r in db.query("SELECT local_path FROM reference_items WHERE post_id IN ('IG_P3_DUP_A','IG_P3_DUP_B')")}
    assert len(paths) == 1
    assert db.query_one("SELECT COUNT(*) AS n FROM media_assets WHERE phash=?", (first["item"]["phash"],))["n"] == 1


def test_reference_rights_upgrade_requires_note_and_four_values():
    out = _seed_reference(rights="reference_only")
    with pytest.raises(Exception) as exc:
        reference.decide({"item_id": out["item"]["id"], "rights_status": "licensed", "rights_note": ""}, ws="demo")
    assert getattr(exc.value, "code", "") == "E_BAD_REQUEST"
    updated = reference.decide({"item_id": out["item"]["id"], "rights_status": "licensed", "rights_note": "书面授权 2026-01-01 / IG 私信"}, ws="demo")
    assert updated["rights_status"] == "licensed"
    stats = reference.reference_meta(ws="demo")
    assert set(stats["rights"]) == {"unknown", "reference_only", "licensed", "owned"}


def test_reference_filters_rights_media_aspect():
    _seed_reference("IG_FILTER_1", rights="reference_only")
    result = reference.list_items({"rights_status": "reference_only", "media_type": "image", "aspect": "4:5"}, ws="demo")
    assert any(i["post_id"] == "IG_FILTER_1" for i in result["items"])
    empty = reference.list_items({"rights_status": "owned"}, ws="demo")
    assert empty["items"] == []


def test_reference_tag_and_export_csv_escapes_formula():
    out = _seed_reference("IG_EXPORT_1", caption="=SUM(A1:A2) home organization")
    tagged = reference.tag_item({"item_id": out["item"]["id"], "scene_tags": ["shelf", "closet"], "style_tags": "warm,minimal"}, ws="demo")
    assert tagged["tags"]["scene"] == ["shelf", "closet"]
    assert tagged["tags"]["style"] == ["warm", "minimal"]
    exported = reference.export_items({}, ws="demo")
    text = Path(exported["path"]).read_text(encoding="utf-8-sig")
    assert exported["rows"] == 1
    assert "'=SUM(A1:A2)" in text


def test_reference_duplicates_endpoint_groups_original_and_copies():
    data = phash.demo_png(80, 80, "checker", 11)
    _seed_reference("IG_DUP_ORIG", bytes_data=data)
    _seed_reference("IG_DUP_COPY", bytes_data=data)
    groups = reference.list_duplicates(ws="demo")
    assert groups["count"] == 1
    assert groups["groups"][0]["original"]["post_id"] == "IG_DUP_ORIG"
    assert groups["groups"][0]["same_images"][0]["post_id"] == "IG_DUP_COPY"


def test_reference_rejects_local_path_outside_media():
    tmp = Path(settings.EVIDENCE_DIR) / "outside.png"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(phash.demo_png(20, 20))
    with pytest.raises(Exception) as exc:
        reference._ingest_item({"post_id": "OUTSIDE", "local_path": str(tmp), "rights_status": "unknown"},
                               ws="demo", collection_id=reference.create_collection({"name": "x"}, ws="demo")["id"],
                               download=False, source="test")
    assert getattr(exc.value, "code", "") == "E_BAD_REQUEST"


# ---------------------------------------------------------------- studio / thread / bases

def test_studio_product_reads_only_product_fields_and_reports_gaps():
    p = _seed_product(with_dims=False)
    product = studio.get_product(p["product_id"], ws="demo")
    assert product["title"].startswith("示例")
    assert "dimension" in product["missing_fields"]
    assert any(g["field"] == "dimension" for g in product["gaps"])
    assert product["image_ready"] is False


def test_thread_style_stable_per_product_account():
    p = _seed_product()
    first = _bind(p)
    second = studio.get_thread(p["product_id"], p["account"], "demo")
    assert first["id"] == second["id"]
    assert first["style"] == second["style"]
    assert first["conversation_id"] == second["conversation_id"]


def test_product_update_marks_thread_stale_and_batch_rejected():
    p = _seed_product()
    _bind(p)
    bases = _prepare_bases(p)
    db.execute("UPDATE products SET updated_at='2026-11-24T23:59:59+08:00' WHERE id=?", (p["product_id"],))
    thread = studio.get_thread(p["product_id"], p["account"], "demo")
    assert thread["stale"] is True
    with pytest.raises(Exception) as exc:
        studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": bases[:2]}, ws="demo")
    assert getattr(exc.value, "code", "") == "E_THREAD_STALE"


def test_batch_requires_two_to_three_unique_bases():
    p = _seed_product(); _bind(p); bases = _prepare_bases(p)
    with pytest.raises(Exception) as exc:
        studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": bases[:1]}, ws="demo")
    assert getattr(exc.value, "code", "") == "E_BAD_REQUEST"
    with pytest.raises(Exception) as exc:
        studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": bases + ["asset:999"]}, ws="demo")
    assert getattr(exc.value, "code", "") == "E_BAD_REQUEST"


def test_base_used_once_rejects_second_batch():
    p = _seed_product(); _bind(p); bases = _prepare_bases(p)
    first = studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": bases[:2]}, ws="demo")
    assert first["status"] == "done"
    with pytest.raises(Exception) as exc:
        studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": [bases[0], bases[2]]}, ws="demo")
    assert getattr(exc.value, "code", "") == "E_BASE_USED"


def test_batch_mock_progress_and_all_generated_ai_disclosed():
    p = _seed_product(); _bind(p); bases = _prepare_bases(p)
    batch = studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": bases}, ws="demo")
    assert batch["total"] == 3 and batch["done"] == 3 and batch["failed"] == 0
    assert batch["progress"]["done"] == 3
    for gen in batch["generations"]:
        assert gen["mock"] is True
        assert gen["asset"]["path"].startswith("mock://")
        assert gen["asset"]["status"] == "draft"
        assert gen["asset"]["ai_disclosed"] == 1
        assert gen["asset"]["rights_status"] == "unknown"


def test_mock_asset_cannot_qa_or_be_edit_parent():
    p = _seed_product(); _bind(p); bases = _prepare_bases(p, 2)
    batch = studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": bases}, ws="demo")
    asset_id = batch["generations"][0]["asset"]["id"]
    with pytest.raises(Exception):
        studio.submit_qa({"asset_id": asset_id, "checks": {k: True for k in studio.QA_KEYS}, "reviewer": "r"}, ws="demo")
    with pytest.raises(Exception):
        studio.edit_asset({"parent_asset_id": asset_id, "region": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}, "prompt": "改细纹理"}, ws="demo")


# ---------------------------------------------------------------- QA / set / edit / export

def test_qa_rejects_missing_check_and_reviewer():
    p = _seed_product(); asset_id = _seed_asset(p["product_id"])
    with pytest.raises(Exception) as exc:
        studio.submit_qa({"asset_id": asset_id, "checks": {"subject_ok": True}, "reviewer": "r"}, ws="demo")
    assert "缺项" in str(exc.value)
    with pytest.raises(Exception) as exc:
        studio.submit_qa({"asset_id": asset_id, "checks": {k: True for k in studio.QA_KEYS}, "reviewer": ""}, ws="demo")
    assert "复核人" in str(exc.value)


def test_qa_failure_sets_qa_failed_and_cannot_enter_set():
    p = _seed_product(); asset_id = _seed_asset(p["product_id"])
    checks = {k: True for k in studio.QA_KEYS}; checks["material_ok"] = False
    data = studio.submit_qa({"asset_id": asset_id, "checks": checks, "reviewer": "复核人A"}, ws="demo")
    assert data["passed"] is False
    assert db.query_one("SELECT status FROM media_assets WHERE id=?", (asset_id,))["status"] == "qa_failed"
    with pytest.raises(Exception):
        studio.create_set({"product_id": p["product_id"], "asset_ids": [asset_id, asset_id + 1], "rights_status": "owned"}, ws="demo")


def test_qa_pass_then_set_hero_roles_and_status():
    p = _seed_product(); a1 = _seed_asset(p["product_id"], "a1.png"); a2 = _seed_asset(p["product_id"], "a2.png")
    for aid in (a1, a2):
        assert _qa_pass(aid)["passed"] is True
    set_row = studio.create_set({"product_id": p["product_id"], "asset_ids": [a1, a2], "rights_status": "owned", "title": "测试图组"}, ws="demo")
    assert set_row["status"] == "ready"
    assert set_row["hero_asset_id"] == a1
    assert [x["role"] for x in set_row["assets"]] == ["main", "detail"]
    assert all(x["status"] == "ready" for x in set_row["assets"])
    assert set_row["ai_disclosure"]["disclosed"] is True
    assert all(x["ai_disclosed"] == 1 for x in set_row["assets"])


def test_set_requires_two_assets_and_rights_confirmation():
    p = _seed_product(); a1 = _seed_asset(p["product_id"], "one.png"); _qa_pass(a1)
    with pytest.raises(Exception):
        studio.create_set({"product_id": p["product_id"], "asset_ids": [a1], "rights_status": "owned"}, ws="demo")
    a2 = _seed_asset(p["product_id"], "two.png"); _qa_pass(a2)
    with pytest.raises(Exception):
        studio.create_set({"product_id": p["product_id"], "asset_ids": [a1, a2], "rights_status": ""}, ws="demo")


def test_set_reorder_updates_ordinals_and_hero():
    p = _seed_product(); ids = [_seed_asset(p["product_id"], f"r{i}.png") for i in range(3)]
    for aid in ids: _qa_pass(aid)
    set_row = studio.create_set({"product_id": p["product_id"], "asset_ids": ids, "rights_status": "owned"}, ws="demo")
    new_order = [ids[2], ids[0], ids[1]]
    moved = studio.reorder_set({"set_id": set_row["id"], "asset_ids": new_order}, ws="demo")
    assert moved["hero_asset_id"] == new_order[0]
    assert [a["asset_id"] for a in moved["assets"]] == new_order
    assert [a["ordinal"] for a in moved["assets"]] == [0, 1, 2]


def test_edit_requires_region_and_rejects_whole_image_or_large_area():
    p = _seed_product(); aid = _seed_asset(p["product_id"]); _qa_pass(aid)
    with pytest.raises(Exception):
        studio.edit_asset({"parent_asset_id": aid, "prompt": "改细纹理"}, ws="demo")
    with pytest.raises(Exception):
        studio.edit_asset({"parent_asset_id": aid, "region": {"x": 0, "y": 0, "w": 0.8, "h": 0.8}, "prompt": "改细纹理"}, ws="demo")
    with pytest.raises(Exception):
        studio.edit_asset({"parent_asset_id": aid, "region": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}, "prompt": "整图重绘，换背景"}, ws="demo")


def test_export_group_writes_two_csv_with_assets():
    p = _seed_product(); ids = [_seed_asset(p["product_id"], f"e{i}.png") for i in range(2)]
    for aid in ids: _qa_pass(aid)
    set_row = studio.create_set({"product_id": p["product_id"], "asset_ids": ids, "rights_status": "owned"}, ws="demo")
    data = studio.export_group({"set_id": set_row["id"]}, ws="demo")
    assert len(data["files"]) == 2
    for f in data["files"]:
        text = Path(f["path"]).read_text(encoding="utf-8-sig")
        assert f["path"].endswith(".csv")
        assert "顺序" in text or "提示词" in text
        assert "数据缺失" not in text


def test_publication_mark_refuses_mock_via_api(client):
    p = _seed_product(); _bind(p); bases = _prepare_bases(p, 2)
    batch = studio.create_batch({"product_id": p["product_id"], "account_handle": p["account"], "bases": bases}, ws="demo")
    asset_id = batch["generations"][0]["asset"]["id"]
    resp = client.post("/api/v1/m5/publication_mark", json={"asset_id": asset_id},
                       headers={"X-Workspace-Id": "demo"})
    assert resp.status_code == 400
    assert resp.get_json()["ok"] is False
    assert resp.get_json()["error"]["code"] == "E_BAD_REQUEST"


def test_publication_mark_refuses_reference_original_and_non_ready(client):
    ref = _seed_reference("IG_PUB_REFUSE")
    resp = client.post("/api/v1/m5/publication_mark", json={"asset_id": ref["item"]["media_asset_id"]},
                       headers={"X-Workspace-Id": "demo"})
    assert resp.status_code == 400
    assert "参考原图" in resp.get_json()["error"]["message"]
    p = _seed_product(); aid = _seed_asset(p["product_id"])
    resp = client.post("/api/v1/m5/publication_mark", json={"asset_id": aid},
                       headers={"X-Workspace-Id": "demo"})
    assert resp.status_code == 400
    assert "不是 ready" in resp.get_json()["error"]["message"]


def test_api_envelope_workspace_header_and_file_serving(client):
    out = _seed_reference("IG_API_1")
    ok = client.get("/api/v1/m5/reference_stats", headers={"X-Workspace-Id": "demo"})
    assert ok.status_code == 200
    assert ok.get_json()["ok"] is True
    bad = client.get("/api/v1/m5/reference_stats", headers={"X-Workspace-Id": "no_such_ws"})
    assert bad.status_code == 404
    assert bad.get_json()["error"]["code"] == "E_WORKSPACE_UNKNOWN"
    file_resp = client.get(f"/api/v1/m5/reference_file?id={out['item']['id']}", headers={"X-Workspace-Id": "demo"})
    assert file_resp.status_code == 200
    assert file_resp.mimetype == "image/png"


def test_p3_pages_are_neutral_no_forbidden_brand_or_left_nav():
    pages = Path(__file__).resolve().parents[1] / "app" / "web" / "pages"
    for name in ("Instagram参考库.html", "ins素材库.html", "图文工作台.html",
                 "instagram.js", "ins素材库.js", "image-studio.js", "p3.css", "ins素材库.css"):
        text = (pages / name).read_text(encoding="utf-8")
        for forbidden in ("\u96c5\u56fe", "\u0059\u0041\u0054\u0055", "\u0047\u0049\u0047\u0041", "\u0047\u0049\u004a\u0041", "\u0067\u0069\u0067\u0061"):
            assert forbidden not in text, f"{name} 出现禁用词 {forbidden}"
    for name in ("Instagram参考库.html", "ins素材库.html", "图文工作台.html"):
        text = (pages / name).read_text(encoding="utf-8")
        assert 'id="rail"' not in text
        assert "g3-subnav" not in text
        assert "/nav.js" in text
