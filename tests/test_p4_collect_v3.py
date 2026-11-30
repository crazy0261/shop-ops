"""P4 采集 v3：快照收件箱、归一、封面失败、三重判重、筛选/分面/CSV。"""

from __future__ import annotations

import io
import json
from datetime import datetime
from pathlib import Path

from core import db
from modules.m9_studio import collect, snapshot_files as snapshot_fs


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _write_snapshot(name: str, items: list[dict]) -> Path:
    path = snapshot_fs.collect_dir() / name
    path.write_text(json.dumps({"data": {"total": len(items), "list": items}}, ensure_ascii=False), encoding="utf-8")
    return path


def _raw(video_id: str = "v1", **extra) -> dict:
    payload = {
        "id": video_id,
        "tiktokUrl": f"https://www.tiktok.com/@test/video/{video_id}",
        "title": "#Box #Home finally a storage box for the corner",
        "seconds": 21,
        "playCnt": 1200,
        "likeCnt": 80,
        "commentCnt": 7,
        "forwardCnt": 3,
        "collectCnt": 9,
        "interactionRate": 0.075,
        "pubTime": 1770000000000,
        "creator": {"id": "author-1", "name": "Test Creator", "handleName": "test_creator", "fansCnt": 12000},
        "product": {"id": "p-1", "title": "Storage Box", "price": "19.99", "currency": "USD", "catName": "Home"},
        "cover": "https://example.invalid/cover.jpg",
    }
    payload.update(extra)
    return payload


def _item(video_id: str = "v1", **over) -> int:
    fields = {
        "workspace_id": "demo",
        "video_id": video_id,
        "url": f"https://www.tiktok.com/@test/video/{video_id}",
        "title": f"Title {video_id}",
        "author_id": "author-1",
        "author_name": "Test Creator",
        "author_handle": "test_creator",
        "duration_s": 20.0,
        "plays": 100,
        "likes": 10,
        "comments": 2,
        "shares": 1,
        "collects": 3,
        "pub_time": _now(),
        "hashtags": "#Box",
        "product_id": "p-1",
        "product_title": "Storage Box",
        "product_price": "19.99",
        "product_currency": "USD",
        "category_name": "收纳盒",
        "cover_path": "",
        "phash": "",
        "template_key": "product_demo",
        "source": "test",
        "collected_at": _now(),
        "created_at": _now(),
        "is_test": 1,
        "kept": 1,
        "dedupe_reason": "",
    }
    fields.update(over)
    columns = list(fields)
    db.execute(
        f"INSERT INTO video_items ({', '.join(columns)}) VALUES ({', '.join(['?'] * len(columns))})",
        tuple(fields.values()),
    )
    return int(db.query_one("SELECT last_insert_rowid() AS id")["id"])


def test_normalize_keeps_missing_metrics_as_null_and_skips_bad_rows():
    item, skip = snapshot_fs.normalize(_raw("v-null", playCnt=None, likeCnt=None), "storage box")
    assert skip is None
    assert item["video_id"] == "v-null"
    assert item["plays"] is None
    assert item["likes"] is None
    assert item["product_title"] == "Storage Box"
    assert item["hashtags"] == "#Box #Home"

    item, skip = snapshot_fs.normalize({"tiktokUrl": "https://example.com/x"}, "kw")
    assert item is None and skip == snapshot_fs.SKIP_NO_ID

    item, skip = snapshot_fs.normalize({"id": "v-no-url"}, "kw")
    assert item is None and skip == snapshot_fs.SKIP_NO_URL


def test_import_snapshot_download_covers_false_keeps_real_nulls_and_marks_cover_missing():
    _write_snapshot("p4_box_us_raw.json", [_raw("v-1", playCnt=None)])
    result = collect.import_snapshot("demo", "p4_box_us_raw.json", keyword="storage box", download_covers=False)
    assert result["imported"] == 1
    assert result["inserted"] == 1
    row = db.query_one("SELECT * FROM video_items WHERE workspace_id='demo' AND video_id='v-1'")
    assert row["plays"] is None
    assert row["likes"] == 80
    assert not row.get("cover_path")
    assert row["error_code"] == "E_COLLECT_COVER_MISSING"
    assert result["snapshot"]["status"] == "ready"
    assert result["snapshot"]["kept_count"] == 1


def test_reimport_same_snapshot_is_idempotent_and_does_not_duplicate_video_id():
    _write_snapshot("p4_reimport_us_raw.json", [_raw("v-reimport")])
    first = collect.import_snapshot("demo", "p4_reimport_us_raw.json", keyword="box", download_covers=False)
    assert first["inserted"] == 1
    second = collect.import_snapshot("demo", "p4_reimport_us_raw.json", keyword="box", download_covers=False)
    assert second["inserted"] == 0
    assert second["updated"] == 1
    assert db.query("SELECT id FROM video_items WHERE workspace_id='demo' AND video_id='v-reimport'").__len__() == 1


def test_cover_failure_is_persisted_with_reason_and_no_placeholder(monkeypatch):
    _write_snapshot("box_us_raw_cover_fail.json", [_raw("v-cover-fail")])
    monkeypatch.setattr(collect, "_cover_job", lambda item: {"ok": False, "reason": "403 防盗链"})
    result = collect.import_snapshot("demo", "box_us_raw_cover_fail.json", keyword="box", download_covers=True)
    assert result["covers_ok"] == 0
    assert result["covers_miss"] == 1
    row = db.query_one("SELECT * FROM video_items WHERE workspace_id='demo' AND video_id='v-cover-fail'")
    assert not row.get("cover_path")
    assert row["error_code"] == "E_COLLECT_COVER_FETCH_FAILED"
    assert "未生成占位图" in row["error_message"]


def test_cover_backfill_failure_preserves_reason_and_does_not_place_fake_image(monkeypatch):
    item_id = _item("v-backfill-fail", cover_url="https://example.invalid/cover.jpg", cover_path="")
    monkeypatch.setattr(collect, "_cover_job", lambda item: {"ok": False, "reason": "403 防盗链"})
    result = collect.cover_backfill("demo", limit=1)
    assert result["attempted"] == 1
    assert result["ok"] == 0
    assert result["miss"] == 1
    row = db.query_one("SELECT * FROM video_items WHERE id=?", (item_id,))
    assert not row.get("cover_path")
    assert row["error_code"] == "E_COLLECT_COVER_FETCH_FAILED"
    assert "未生成占位图" in row["error_message"]


def test_heif_cover_without_converter_is_rejected(monkeypatch):
    monkeypatch.setattr(collect.shutil, "which", lambda _name: None)
    data = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 24
    assert collect._normalize_cover(data, ".png") is None


def test_dedupe_same_author_same_template_caps_at_three():
    ids = [_item(f"v-quota-{i}", plays=100 - i, template_key="product_demo") for i in range(5)]
    stats = collect.run_dedupe("demo", emit_event=False, refresh=False)
    assert stats["kept"] == 3
    assert stats["capped"] == 2
    assert stats["dup"] == 0
    kept = [r for r in db.query("SELECT id, kept, dup_of FROM video_items WHERE workspace_id='demo'") if r["kept"] == 1]
    assert len(kept) == 3
    assert all(r["dup_of"] is None for r in db.query("SELECT id, kept, dup_of FROM video_items WHERE workspace_id='demo'") if r["kept"] == 0)


def test_dedupe_phash_same_author_and_duration_marks_duplicate():
    high = _item("v-hash-high", author_id="hash-author", template_key="problem_solution",
                 phash="ff00ff00ff00ff00", duration_s=20, plays=5000)
    low = _item("v-hash-low", author_id="hash-author", template_key="product_demo",
                phash="ff00ff00ff00ff00", duration_s=21, plays=10)
    stats = collect.run_dedupe("demo", emit_event=False, refresh=False)
    assert stats["dup"] == 1
    row = db.query_one("SELECT * FROM video_items WHERE id=?", (low,))
    assert row["kept"] == 0
    assert row["dup_of"] == high


def test_filters_facets_export_and_formula_escape(tmp_path):
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"not-a-real-png-but-file-exists")
    a = _item("v-filter-a", cover_path=str(cover), category_name="收纳盒", product_title="Box A", plays=100)
    b = _item("v-filter-b", cover_path="", category_name="车载收纳", product_title="", kept=0, dup_of=a, plays=0)
    c = _item("v-filter-c", cover_path=str(cover), category_name="", product_title="Bag C", plays=50)
    d = _item("v-filter-d", cover_path="", category_name="收纳盒", product_title="Box D", kept=0, plays=10)

    rows, total = collect.list_items("demo", filters={"cover": "missing"})
    assert total == 2
    assert {r["id"] for r in rows} == {b, d}

    rows, total = collect.list_items("demo", filters={"category": "收纳盒"})
    assert total == 2
    assert {r["id"] for r in rows} == {a, d}

    rows, total = collect.list_items("demo", filters={"q": "Bag C"})
    assert total == 1 and rows[0]["product_title"] == "Bag C"

    facets = collect.facets("demo")
    assert facets["counts"]["all"] == 4
    assert facets["counts"]["kept"] == 2
    assert facets["counts"]["dup"] == 1
    assert facets["counts"]["capped"] == 1
    assert facets["counts"]["cover_ok"] == 2
    assert facets["counts"]["cover_missing"] == 2
    assert facets["counts"]["product_yes"] == 3

    assert collect.export_rows("demo", {"q": "=HYPERLINK"}) == []
    _item("v-formula", title='=HYPERLINK("http://evil")', cover_path=str(cover))
    rows = collect.export_rows("demo", {"q": "=HYPERLINK"})
    assert rows and rows[0]["title"].startswith("=")


def test_refresh_cases_prunes_cases_outside_top_limit():
    for i in range(15):
        _item(f"v-case-{i}", plays=1000 - i, score=1000 - i)
    assert collect.refresh_cases("demo") == 12
    assert len(collect.list_cases("demo")) == 12

    _item("v-case-new", plays=99999, score=99999)
    assert collect.refresh_cases("demo") == 12
    cases = collect.list_cases("demo")
    assert len(cases) == 12
    assert any(c["video_item_id"] == db.query_one(
        "SELECT id FROM video_items WHERE workspace_id='demo' AND video_id='v-case-new'")["id"] for c in cases)


def test_snapshot_upload_lists_and_imports_json(client):
    payload = json.dumps({"data": {"total": 1, "list": [_raw("v-upload")]}}, ensure_ascii=False).encode("utf-8")
    resp = client.post(
        "/api/v1/m6/snapshot_upload",
        data={"file": (io.BytesIO(payload), "p4_upload_us_raw.json")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["items"] == 1
    assert data["name"] == "p4_upload_us_raw.json"

    files = client.get("/api/v1/m6/snapshot_files").get_json()["data"]
    uploaded = next(f for f in files if f["name"] == "p4_upload_us_raw.json")
    assert uploaded["status"] == "new"
    assert uploaded["items"] == 1

    imported = client.post(
        "/api/v1/m6/collect_snapshot",
        json={"snapshot": "p4_upload_us_raw.json", "keyword": "box", "download_covers": False},
    )
    assert imported.status_code == 200
    assert imported.get_json()["data"]["imported"] == 1

    files = client.get("/api/v1/m6/snapshot_files").get_json()["data"]
    uploaded = next(f for f in files if f["name"] == "p4_upload_us_raw.json")
    assert uploaded["status"] == "imported"
    assert uploaded["imported_count"] == 1


def test_export_csv_has_bom_and_escapes_formula(client):
    _item("v-csv", title='=1+1', cover_path="")
    resp = client.get("/api/v1/m6/video_export?dedupe=all")
    assert resp.status_code == 200
    assert resp.data.startswith(b"\xef\xbb\xbf")
    text = resp.data.decode("utf-8-sig")
    assert "'=1+1" in text
    assert "text/csv" in resp.headers["Content-Type"]
    assert "X-Content-Type-Options" in resp.headers


def test_bad_snapshot_file_is_visible_with_reason():
    path = snapshot_fs.collect_dir() / "p4_bad_us_raw.json"
    path.write_text("{not-json", encoding="utf-8")
    files = snapshot_fs.list_files()
    bad = next(f for f in files if f["name"] == "p4_bad_us_raw.json")
    assert bad["status"] == "bad"
    assert "合法 JSON" in bad["error"]


def test_snapshot_facets_include_real_counts_without_fake_zero():
    _write_snapshot("p4_facet_us_raw.json", [_raw("v-facet", playCnt=0, likeCnt=None)])
    collect.import_snapshot("demo", "p4_facet_us_raw.json", keyword="box", download_covers=False)
    facets = collect.facets("demo")
    row = db.query_one("SELECT plays, likes FROM video_items WHERE workspace_id='demo' AND video_id='v-facet'")
    assert row["plays"] == 0
    assert row["likes"] is None
    assert facets["counts"]["all"] == 1


def test_cover_source_is_persisted_without_faking_official_or_first_frame(monkeypatch):
    _write_snapshot("p4_cover_source_us_raw.json", [_raw("v-cover-source")])
    result = collect.import_snapshot("demo", "p4_cover_source_us_raw.json", keyword="box", download_covers=False)
    assert result["imported"] == 1
    row = db.query_one("SELECT * FROM video_items WHERE workspace_id='demo' AND video_id='v-cover-source'")
    assert not row.get("cover_path")
    assert row["cover_source"] == "missing"

    monkeypatch.setattr(collect, "_cover_job", lambda item: {
        "ok": True, "data": b"test-cover", "ext": ".jpg", "phash": "ff00ff00ff00ff00",
    })
    _write_snapshot("p4_cover_source_ok_us_raw.json", [_raw("v-cover-source-ok")])
    result = collect.import_snapshot("demo", "p4_cover_source_ok_us_raw.json", keyword="box", download_covers=True)
    assert result["covers_ok"] == 1
    row = db.query_one("SELECT * FROM video_items WHERE workspace_id='demo' AND video_id='v-cover-source-ok'")
    assert row.get("cover_path")
    assert row["cover_source"] == "tiktok_cover"


def test_csv_exports_cover_source_and_first_frame_note(client, tmp_path):
    cover = tmp_path / "cover-source.png"
    cover.write_bytes(b"not-a-real-png-but-file-exists")
    _item("v-cover-official", cover_path=str(cover), cover_source="tiktok_cover")
    _item("v-cover-first-frame", cover_path=str(cover), cover_source="first_frame")
    _item("v-cover-missing", cover_path="", cover_source="missing")
    resp = client.get("/api/v1/m6/video_export?dedupe=all")
    assert resp.status_code == 200
    text = resp.data.decode("utf-8-sig")
    header = text.splitlines()[0]
    assert "封面来源" in header
    assert "封面备注" in header
    assert "TikTok封面" in text
    assert "临时首帧" in text
    assert "临时封面：视频首帧截图，非官方封面" in text
