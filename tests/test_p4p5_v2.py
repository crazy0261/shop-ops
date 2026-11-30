"""P4/P5 v2 验收：采集不编数、八段状态机、回传校验、双平台预检/配额/证据。"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from config import settings
from core import db
from modules.m9_studio import collect, production, schema as studio_schema
from modules.m10_publish import plans, schema as publish_schema


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _product(title: str = "Test storage bin") -> int:
    now = _now()
    db.execute(
        "INSERT INTO products (workspace_id, source_type, source_ref, title, category_id, status, is_test, created_at, updated_at) "
        "VALUES ('demo','manual','TEST-P4',?,'home','ready',1,?,?)",
        (title, now, now),
    )
    return int(db.query_one("SELECT last_insert_rowid() AS id")["id"])


def _account(platform: str = "tiktok", handle: str = "test_tt_01") -> int:
    now = _now()
    db.execute(
        "INSERT INTO accounts (workspace_id, platform, handle, label, env_profile, daily_limit, timezone, status, "
        "content_types, notes, is_test, updated_at) VALUES ('demo',?,?,?,'env-test',?,'America/Los_Angeles','active',?,?,1,?)",
        (platform, handle, handle, 15 if platform == "tiktok" else 8,
         '["video","photo"]', "SANDBOX only", now),
    )
    return int(db.query_one("SELECT last_insert_rowid() AS id")["id"])


def _fixture(index: int = 1, duration: int = 3, size: str = "540x960") -> Path:
    root = Path(settings.DATA_DIR) / "media" / "test_fixtures"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"p4p5_{index}_{duration}_{size}.mp4"
    if path.exists() and path.stat().st_size:
        return path
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x334455:s={size}:d={duration}:r=30",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return path


def _prompt(pid: int, **extra) -> dict:
    payload = {
        "production_id": pid,
        "image_pack": [{"path": str(_fixture(90)), "origin": "test"}],
        "hook": "POV: the corner you keep avoiding",
        "cta": "Tap the product card to check the size chart.",
        "voiceover": "One bin. One corner.",
        "subtitles": "One bin. Cleaner floor.",
        "change_note": "test prompt",
    }
    payload.update(extra)
    return production.create_prompt("demo", payload, actor="test")


def _to_return(pid: int) -> dict:
    prod = production.create_production("demo", {
        "product_id": pid,
        "brief": {"duration_s": 3, "ratio": "9:16", "budget_points": 30, "audience": "test"},
    }, actor="test")
    selected = production.select_direction("demo", {"production_id": prod["id"], "direction_id": prod["directions"][0]["id"]}, actor="test")
    assert selected["production"]["stage"] == "prompt"
    _prompt(prod["id"])
    check = production.check_prompt("demo", {"production_id": prod["id"]}, actor="test")
    assert check["must_fix"] == 0, check
    production.qc_confirm("demo", {"production_id": prod["id"], "confirmed_by": "test"}, actor="test")
    production.generation_submit("demo", {
        "production_id": prod["id"], "budget_points": 10,
        "project_url": "sandbox://test/project", "channel": "test",
    }, actor="test")
    return production.get_production("demo", prod["id"])


def _plan(account_handle: str = "test_tt_01", media: Path | None = None,
          when: str = "2026-11-29T09:00:00-08:00", platform: str = "tiktok",
          caption: str = "Test caption AI-generated.", product_id: int | None = None):
    return plans.create_plan("demo", {
        "platform": platform, "account_handle": account_handle, "content_type": "video",
        "media": [{"path": str(media or _fixture()), "kind": "video"}],
        "caption": caption, "hashtags": ["#TikTokShop", "#SandboxDemo", "#Test"],
        "product_id": product_id, "product_name": "Test product" if product_id else "",
        "music_mode": "original", "commercial_disclosure": "none", "ai_label": "AI-generated",
        "scheduled_at": when, "scheduled_timezone": "America/Los_Angeles",
    }, actor="test")


@pytest.fixture(autouse=True)
def boot():
    studio_schema.reset_for_tests()
    publish_schema.reset_for_tests()
    studio_schema.ensure()
    publish_schema.ensure()
    yield


def test_collect_failure_keeps_error_code_without_metrics():
    row = collect.record_failure("demo", "manual", "E_COLLECT_NO_ADAPTER", "没有适配器", snapshot_ref="https://x/1")
    assert row["status"] == "failed"
    assert row["error_code"] == "E_COLLECT_NO_ADAPTER"
    assert row["error_message"] == "没有适配器"
    assert row["raw_count"] == 0 and row["imported_count"] == 0
    assert db.query_one("SELECT COUNT(*) AS n FROM video_items WHERE workspace_id='demo'")["n"] == 0


def test_collect_snapshot_import_uses_public_metrics_and_marks_missing_cover():
    collect_dir = Path(settings.DATA_DIR) / "collect"
    collect_dir.mkdir(parents=True, exist_ok=True)
    payload = {"data": {"list": [{
        "id": "v-test-1", "tiktokUrl": "https://www.tiktok.com/@test/video/v-test-1",
        "creator": {"id": "a1", "name": "Test", "handleName": "test", "fansCnt": 1000},
        "title": "Storage box problem first", "playCnt": 1200, "likeCnt": 44,
        "commentCnt": 3, "forwardCnt": 2, "collectCnt": 7, "seconds": 22,
        "interactionRate": 0.05, "cover": "https://example.com/cover.jpg",
        "product": {"id": "p1", "title": "Bin", "price": "32.99", "currency": "USD"},
    }]}}
    (collect_dir / "test_snapshot.json").write_text(json.dumps(payload), encoding="utf-8")
    result = collect.import_snapshot("demo", "test_snapshot.json", keyword="storage box")
    assert result["imported"] == 1
    item = db.query_one("SELECT * FROM video_items WHERE video_id='v-test-1'")
    assert item["plays"] == 1200 and item["likes"] == 44
    assert item["error_code"] == "E_COLLECT_COVER_MISSING"
    assert item["cover_path"] is None


def test_production_three_directions_and_prompt_chain():
    pid = _product()
    prod = production.create_production("demo", {"product_id": pid, "brief": {"duration_s": 3, "ratio": "9:16"}}, actor="test")
    assert len(prod["directions"]) == 3
    assert all(d["id"] for d in prod["directions"])
    selected = production.select_direction("demo", {"production_id": prod["id"], "direction_id": prod["directions"][1]["id"]}, actor="test")
    assert selected["production"]["stage"] == "prompt"
    p1 = _prompt(prod["id"], change_note="v1")
    p2 = _prompt(prod["id"], change_note="v2", cta="Tap the product card.")
    prompts = production.get_production("demo", prod["id"])["prompts"]
    assert [p["version_no"] for p in prompts[:2]] == [2, 1]
    assert prompts[0]["previous_version_id"] == prompts[1]["id"]


def test_qc_blocks_empty_image_pack_then_can_pass():
    pid = _product()
    prod = production.create_production("demo", {"product_id": pid, "brief": {"duration_s": 3}}, actor="test")
    production.select_direction("demo", {"production_id": prod["id"], "direction_id": prod["directions"][0]["id"]}, actor="test")
    _prompt(prod["id"], image_pack=[], cta="")
    check = production.check_prompt("demo", {"production_id": prod["id"]}, actor="test")
    assert check["passed"] is False
    assert check["must_fix"] >= 2
    assert {i["section"] for i in check["issues"]} >= {"image_pack", "cta"}
    with pytest.raises(Exception):
        production.qc_confirm("demo", {"production_id": prod["id"], "confirmed_by": "test"}, actor="test")


def test_return_validation_blocks_wrong_duration_and_stops_at_return():
    pid = _product()
    prod = _to_return(pid)
    assert prod["stage"] == "return"
    bad = _fixture(2, duration=7)
    result = production.return_video("demo", {
        "production_id": prod["id"], "path": str(bad), "filename": bad.name,
        "watermark_checked": True, "watermark_result": "absent",
    }, actor="test")
    assert result["blocked"] is True
    assert result["blocked_reason"] == "E_VIDEO_DURATION_MISMATCH"
    after = production.get_production("demo", prod["id"])
    assert after["stage"] == "return"
    assert after["blocked_reason"] == "E_VIDEO_DURATION_MISMATCH"


def test_full_production_chain_reaches_publish_with_valid_mp4():
    pid = _product()
    prod = _to_return(pid)
    good = _fixture(3, duration=3)
    result = production.return_video("demo", {
        "production_id": prod["id"], "path": str(good), "filename": good.name,
        "watermark_checked": True, "watermark_result": "absent",
    }, actor="test")
    assert not result["blocked"], result
    production.review_video("demo", {"production_id": prod["id"], "verdict": "pass", "summary": "ok"}, actor="test")
    reviewed = production.get_production("demo", prod["id"])
    assert reviewed["stage"] == "publish"
    assert reviewed["videos"][0]["status"] == "valid"


def test_publish_preflight_12_checks_and_simulated_evidence():
    _account()
    plan = _plan()
    result = plans.preflight("demo", plan, actor="test")
    assert len(result["checks"]) == 12
    assert result["passed"] is True
    published = plans.publish("demo", plans.get_plan("demo", plan["id"]), confirm=True, simulate=True, actor="test")
    assert published["simulated"] is True
    assert published["evidence"]["simulated"] is True
    assert published["evidence"]["platform_ref"].startswith("SBX-")
    row = db.query_one("SELECT status, remote_status, platform_ref FROM publish_plans WHERE id=?", (plan["id"],))
    assert row["status"] == "published" and row["remote_status"] == "published"
    assert Path(published["evidence"]["evidence_path"]).exists()


def test_instagram_product_tag_unavailable_is_explicit_pending():
    _account("instagram", "test_ig_01")
    plan = _plan("test_ig_01", platform="instagram", when="2026-11-29T10:00:00-08:00",
                 product_id=_product("IG product"))
    result = plans.preflight("demo", plan, actor="test")
    check = next(c for c in result["checks"] if c["name"] == "商品可挂")
    assert result["passed"] is True
    assert check["status"] == "pending"
    assert check["plan_value"]["tag"] == "product_tag_unavailable"


def test_quota_and_conflicts_are_blocked_before_publish():
    _account()
    # 15 条 published 占满账号日配额
    for i in range(15):
        p = _plan(media=_fixture(10 + i), when=f"2026-11-29T{9 + i % 10:02d}:{i % 6 * 10:02d}:00-08:00")
        db.execute("UPDATE publish_plans SET status='published', remote_status='published' WHERE id=?", (p["id"],))
    over = _plan(when="2026-11-29T20:00:00-08:00")
    result = plans.preflight("demo", over, actor="test")
    assert result["passed"] is False
    assert any(c["name"] == "账号可用" and c["status"] == "blocked" for c in result["checks"])

    # 清掉配额，验证同账号 15 分钟冲突
    db.execute("UPDATE publish_plans SET status='draft', remote_status='unsubmitted'")
    first = _plan(media=_fixture(40), when="2026-11-30T09:00:00-08:00")
    second = _plan(media=_fixture(41), when="2026-11-30T09:10:00-08:00")
    result2 = plans.preflight("demo", second, actor="test")
    assert result2["passed"] is False
    assert any(c["name"] == "同账号 15 分钟 / 同素材 24h" and c["status"] == "blocked" for c in result2["checks"])
    assert first["id"] != second["id"]


def test_return_validation_blocks_low_resolution():
    pid = _product()
    prod = _to_return(pid)
    low = _fixture(4, duration=3, size="360x640")
    result = production.return_video("demo", {
        "production_id": prod["id"], "path": str(low), "filename": low.name,
        "watermark_checked": True, "watermark_result": "absent",
    }, actor="test")
    assert result["blocked"] is True
    assert result["blocked_reason"] == "E_VIDEO_RESOLUTION_TOO_LOW"
    assert production.get_production("demo", prod["id"])["stage"] == "return"


def test_publish_handoff_creates_plan_for_valid_video(client):
    _account("tiktok", "test_tt_01")
    pid = _product("Handoff bin")
    prod = _to_return(pid)
    good = _fixture(5, duration=3)
    result = production.return_video("demo", {
        "production_id": prod["id"], "path": str(good), "filename": good.name,
        "watermark_checked": True, "watermark_result": "absent",
    }, actor="test")
    assert not result["blocked"], result
    production.review_video("demo", {"production_id": prod["id"], "verdict": "pass", "summary": "ok"}, actor="test")
    resp = client.post("/api/v1/m6/production_publish_handoff", json={
        "production_id": prod["id"], "account_handle": "test_tt_01",
        "caption": "Handoff test", "scheduled_at": "2026-11-30T18:00:00-08:00",
    })
    assert resp.status_code == 200, resp.get_json()
    plan = resp.get_json()["data"]["plan"]
    assert plan["source_production_id"] == prod["id"]
    assert plan["account_handle"] == "test_tt_01"


def test_g4_pages_contain_no_legacy_brand_and_share_nav():
    import re
    pages = ["TikTok采集台.html", "爆款视频库.html", "视频工作台.html", "发布工作台.html", "资金台账.html", "经营日报.html"]
    brand = re.compile("|".join((
        "\u96c5\u56fe", "\u0059\u0041\u0054\u0055",
        "\u0047\u0049\u0047\u0041", "\u0047\u0049\u004a\u0041",
        "\u0067\u0069\u0067\u0061",
    )), re.I)
    for name in pages:
        text = (Path(settings.WEB_DIR) / "pages" / name).read_text(encoding="utf-8")
        assert not brand.search(text), f"{name} 仍有旧品牌字样"
    nav = (Path(settings.WEB_DIR) / "nav.js").read_text(encoding="utf-8")
    assert "电商工作台" in nav
