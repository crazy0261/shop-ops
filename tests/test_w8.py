"""W8 视频工作台验收：快照导入 / 三重去重 / 规则拉片 / 15 镜 / 导出。"""

from __future__ import annotations

import csv
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import db
from core.errors import BadRequest
from modules.m4_image import phash
from modules.m5_video import analyze, collect, dedupe, schema, storyboard

LICENSE_NOTE = collect.LICENSE_NOTE


@pytest.fixture(autouse=True)
def clean_m5(clean_state):
    schema.ensure()
    for table in ("m5_video_items", "m5_collect_runs"):
        db.execute(f"DELETE FROM {table}")
    yield


@pytest.fixture()
def demo() -> SimpleNamespace:
    from modules.m4_image import service

    result = service.seed_demo()
    return SimpleNamespace(
        p1=result["created"][0]["product_id"],
        p2=result["created"][1]["product_id"],
    )


def _cover(tmp: Path, seed: int = 0) -> Path:
    path = tmp / f"cover_{seed}.png"
    path.write_bytes(phash.demo_png(96, 96, "gradient", shift=seed * 8))
    return path


def _item(vid: str, author: str, title: str, *, duration: float = 20, plays: int = 1_000_000,
          cover_file: Path | None = None) -> dict:
    raw = {
        "id": vid, "title": title, "seconds": duration, "playCnt": plays, "likeCnt": plays // 20,
        "commentCnt": 10, "forwardCnt": 5, "collectCnt": 3, "interactionRate": 0.061,
        "pubTime": 1763000000,
        "creator": {"id": f"u_{author}", "name": author, "handleName": author, "fansCnt": 88000},
        "product": {"id": f"p_{vid}", "title": "storage box", "price": "29.90", "currency": "USD",
                    "cnCatName": "家居收纳"},
        "tiktokUrl": f"https://www.tiktok.com/@demo/video/{vid}",
    }
    if cover_file is not None:
        raw["cover_file"] = str(cover_file)
    return raw


def _snapshot(tmp: Path, items: list[dict], name: str | None = None) -> str:
    collect.snapshot_dir()
    filename = f"storage_box_us_{name or uuid.uuid4().hex[:8]}.json"
    (collect.SNAPSHOT_DIR / filename).write_text(
        json.dumps({"data": {"total": len(items), "list": items}, "keyword": "storage box"}, ensure_ascii=False),
        encoding="utf-8",
    )
    return filename


def test_import_snapshot_downloads_local_covers_and_phash(tmp_path):
    covers = [_cover(tmp_path, i) for i in range(3)]
    items = [
        _item("v1", "alpha", "Storage box finally fixes my closet", cover_file=covers[0]),
        _item("v2", "beta", "Unboxing a foldable storage box", cover_file=covers[1]),
        _item("v3", "gamma", "3 ways to use this storage box", cover_file=covers[2]),
    ]
    name = _snapshot(tmp_path, items)
    result = collect.import_snapshot(name, download_covers=True)
    assert result["imported"] == 3 and result["covers_ok"] == 3 and result["covers_miss"] == 0
    assert result["kept"] == 3 and result["degraded"] == 0
    rows, total = collect.list_items(kept_only=False)
    assert total == 3
    assert all(r["phash"] and len(r["phash"]) == 16 for r in rows)
    assert all(r["cover_exists"] and r["license_note"] == LICENSE_NOTE and r["is_test"] is True for r in rows)
    run = db.query_one("SELECT * FROM m5_collect_runs ORDER BY id DESC LIMIT 1")
    assert run["covers_ok"] == 3 and run["imported"] == 3


def test_dedupe_three_way_and_author_template_cap():
    items = [
        {"id": "1", "db_id": 1, "author_id": "A", "duration_s": 20, "phash": "0" * 16,
         "template_key": "product_demo", "score": 100},
        {"id": "2", "db_id": 2, "author_id": "A", "duration_s": 20.5, "phash": "0" * 15 + "1",
         "template_key": "product_demo", "score": 90},
        {"id": "3", "db_id": 3, "author_id": "A", "duration_s": 18, "phash": "1" * 16,
         "template_key": "fast_demo", "score": 80},
        {"id": "4", "db_id": 4, "author_id": "A", "duration_s": 16, "phash": "2" * 16,
         "template_key": "fast_demo", "score": 70},
        {"id": "5", "db_id": 5, "author_id": "A", "duration_s": 14, "phash": "4" * 16,
         "template_key": "fast_demo", "score": 60},
        {"id": "6", "db_id": 6, "author_id": "A", "duration_s": 12, "phash": "8" * 16,
         "template_key": "fast_demo", "score": 50},
    ]
    result = dedupe.dedupe_items(items)
    assert result["kept"] == 4, "1 条三重判重 + 4 条保留"
    assert result["dup"] == 1
    assert result["capped"] == 1, "同作者同模板第 4 条要被配额挡下"
    assert result["decisions"]["2"]["dup_of"] == 1
    assert "最优 3 条" in result["decisions"]["6"]["reason"]


def test_dedupe_marks_degraded_without_phash():
    result = dedupe.dedupe_items([
        {"id": "x", "db_id": 7, "author_id": "A", "duration_s": 10, "phash": "",
         "template_key": "story_demo", "score": 1},
    ])
    assert result["kept"] == 1 and result["degraded"] == 1


def test_analyze_is_rule_and_verified_false(tmp_path):
    name = _snapshot(tmp_path, [_item(
        "v10", "delta", "Tired of clutter? This storage box finally fixes it #storage #home",
        duration=22, cover_file=_cover(tmp_path, 0),
    )])
    assert collect.import_snapshot(name, download_covers=True)["kept"] == 1
    row = collect.list_items(kept_only=True)[0][0]
    saved = analyze.save_analysis(row["id"])
    a = saved["analysis"]
    assert a["producer"] == "rule" and a["verified"] is False
    assert a["hook"]["type"] == "提问式"
    assert [s["beat"] for s in a["structure"]][:2] == ["钩子", "问题/痛点"]
    assert "人工" in a["todo"]
    item = db.query_one("SELECT * FROM content_items WHERE id = ?", (saved["content_item_id"],))
    assert item["status"] == "reference" and item["type"] == "video"
    assert db.query_one("SELECT content_item_id FROM m5_video_items WHERE id = ?", (row["id"],))["content_item_id"] == saved["content_item_id"]


def test_storyboard_15_shots_and_guard(tmp_path, demo):
    name = _snapshot(tmp_path, [_item("v20", "epsilon", "Storage box with 72L capacity", duration=25,
                                      cover_file=_cover(tmp_path, 1))])
    collect.import_snapshot(name, download_covers=True)
    row = collect.list_items(kept_only=True)[0][0]
    analyze.save_analysis(row["id"])
    out = storyboard.generate(demo.p1, ref_video_item_id=row["id"])
    assert out["pass"] is True and out["created"] is True
    assert len(out["shots"]) == 15
    assert out["summary"]["total_duration_s"] == 33.0
    assert {s["source"] for s in out["shots"]} <= {"stock", "live", "gen"}
    assert all(s["subtitle"].strip() != s["voiceover"].strip() for s in out["shots"])
    assert out["disclosure"]["text"] and out["disclosure"]["must_keep"] is True
    assert out["guard"]["pass"] is True
    item = db.query_one("SELECT * FROM content_items WHERE id = ?", (out["content_item_id"],))
    assert item["status"] == "ready" and item["ai_disclosed"] == 1 and item["type"] == "video"
    assert out["reference"]["used_for"] == "结构参考，不复用任何画面"


def test_storyboard_reports_gaps_and_never_invents_dimensions(demo):
    out = storyboard.generate(demo.p2)
    assert out["pass"] is True and len(out["shots"]) == 15
    joined = json.dumps(out["shots"], ensure_ascii=False)
    assert "缺尺寸" in " ".join(out["gaps"]) and "缺材质" in " ".join(out["gaps"])
    assert "60 × 40" not in joined and "牛津布" not in joined
    assert out["summary"]["stock"] == 0, "自有素材库存为空，不许标成有现成镜头"


def test_storyboard_export_csv(tmp_path, demo):
    out = storyboard.generate(demo.p2)
    exported = storyboard.export(out["content_item_id"])
    board = Path(exported["storyboard_csv"])
    shoot = Path(exported["shoot_list_csv"])
    assert board.exists() and shoot.exists()
    rows = list(csv.reader(board.open(encoding="utf-8-sig")))
    assert len(rows) == 16 and rows[0][0] == "镜号"
    assert any("AI-assisted" in cell for row in rows for cell in row)
    shots = list(csv.reader(shoot.open(encoding="utf-8-sig")))
    assert len(shots) >= 17 and any(r[0] == "合计" for r in shots)


def test_snapshot_and_cover_api(client, tmp_path):
    name = _snapshot(tmp_path, [
        _item("v30", "zeta", "Storage box demo", cover_file=_cover(tmp_path, 2)),
        _item("v31", "eta", "Storage box closeup", cover_file=_cover(tmp_path, 3)),
    ])
    resp = client.post("/api/v1/m5/collect", json={"snapshot": name})
    body = resp.get_json()
    assert resp.status_code == 200 and body["ok"] is True
    assert body["data"]["covers_ok"] == 2
    assert body["meta"]["thresholds"]["phash_max_hamming"] == 8
    listing = client.get("/api/v1/m5/videos?page=1&size=10").get_json()
    assert listing["meta"]["total"] == 2
    first = listing["data"][0]
    cover = client.get(f"/api/v1/m5/cover?id={first['id']}")
    assert cover.status_code == 200 and cover.mimetype == "image/png"


def test_cover_endpoint_rejects_items_without_local_cover(client, tmp_path):
    name = _snapshot(tmp_path, [_item("v40", "theta", "Storage box without cover")])
    collect.import_snapshot(name, download_covers=False)
    row = collect.list_items(kept_only=True)[0][0]
    assert row["cover_exists"] is False and "封面" in row["missing_fields"]
    resp = client.get(f"/api/v1/m5/cover?id={row['id']}")
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "E_M5_NO_COVER"


def test_snapshot_name_traversal_is_blocked():
    with pytest.raises(BadRequest) as exc:
        collect.resolve_snapshot("../secret.json")
    assert exc.value.code == "E_M5_SNAPSHOT"


def test_storyboard_list_tolerates_other_group_int_shots(demo):
    """G4 的 DEMO VIDEO 用 shots=4（整数）写过 content_items，W8 列表不能因此 500。"""
    db.execute(
        "INSERT INTO content_items (workspace_id, product_id, type, title, script_json, storyboard_json, "
        "asset_ids_json, status, ai_disclosed) VALUES (?, ?, 'video', ?, ?, ?, NULL, 'ready', 1)",
        (storyboard._ws(), demo.p1, "DEMO VIDEO other", '{"structure":"hook"}', '{"structure":"hook","shots":4}'),
    )
    rows = storyboard.list_storyboards()
    assert rows == [], "非本组结构稿不进 15 镜分镜库"
    assert collect.overview()["storyboards"] == 0
    out = storyboard.generate(demo.p1)
    assert len(storyboard.list_storyboards()) == 1
    assert collect.overview()["storyboards"] == 1


def test_classify_and_score_are_stable():
    assert dedupe.classify_template("Unboxing my new storage box", 20, True) == "sensory_unbox"
    assert dedupe.classify_template("Tired of clutter?", 20, True) == "problem_solution"
    assert dedupe.score_item(1_000_000, 50_000, 1_000) == pytest.approx(1000 + 250 + 1)
