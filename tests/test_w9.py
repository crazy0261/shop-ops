"""W9 发布台验收：7 天排期、配额拦截、冲突/重复、变异度、403 与重试、浏览器轨。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from core import db
from core.errors import AppError
from modules.m6_publish import engine


@pytest.fixture(autouse=True)
def clean_g4_tables():
    engine.ensure_schema()
    for table in (
        "m6_job_meta", "m6_publish_attempts", "publish_jobs", "content_items", "media_assets",
        "listings", "products", "accounts", "stores",
    ):
        db.execute(f"DELETE FROM {table}")
    yield


def _account(offset: int = 0) -> int:
    row = db.query_one(
        "SELECT id FROM accounts WHERE workspace_id='demo' ORDER BY id LIMIT 1 OFFSET ?", (offset,)
    )
    assert row, "演示种子没有账号"
    return int(row["id"])


def _content(offset: int = 0) -> int:
    row = db.query_one(
        "SELECT id FROM content_items WHERE workspace_id='demo' ORDER BY id LIMIT 1 OFFSET ?", (offset,)
    )
    assert row, "演示种子没有内容"
    return int(row["id"])


def _today_at(hour: int, minute: int = 0) -> str:
    now = datetime.now().astimezone()
    return datetime(now.year, now.month, now.day, hour, minute, tzinfo=now.tzinfo).isoformat(timespec="seconds")


def test_seven_day_simulation_has_21_live_and_evidence():
    seed = engine.seed_demo("demo")
    assert seed["accounts"] == 4 and seed["content_items"] == 21
    sim = engine.simulate_7day("demo", confirm=True)
    assert sim["mode"] == "sandbox"
    assert sim["days"] == 7
    assert sim["live"] == 21 and sim["failed"] == 0
    assert sim["evidence_files"] == 21
    for day in sim["per_day"]:
        assert len(day["jobs"]) >= 3, day
        for job in day["jobs"]:
            assert job["status"] == "live"
            evidence = Path(job["evidence_path"])
            assert evidence.exists(), job
            payload = json.loads(evidence.read_text(encoding="utf-8"))
            assert payload["simulated"] is True
            assert payload["kind"] == "publish_evidence"
            assert payload["receipt"]["post_id"].startswith("SBX-")


def test_over_quota_is_blocked_with_actionable_hint():
    engine.seed_demo("demo")
    account_id = _account(0)
    now = datetime.now().astimezone()
    for index in range(8):
        scheduled = datetime(now.year, now.month, now.day, 1 + index, 0, tzinfo=now.tzinfo).isoformat(timespec="seconds")
        db.execute(
            "INSERT INTO publish_jobs (workspace_id, content_type, ref_id, account_id, channel, scheduled_at, "
            "status, platform_ref, evidence_path, error_code, attempts) "
            "VALUES ('demo', 'video', ?, ?, 'api', ?, 'live', ?, '/tmp/demo.json', NULL, 1)",
            (str(_content(index)), account_id, scheduled, f"SBX-OLD-{index}"),
        )
    job = engine.create_job("demo", {
        "content_type": "video", "ref_id": _content(8), "account_id": account_id,
        "channel": "api", "scheduled_at": _today_at(23),
    }, allow_past=True)
    with pytest.raises(AppError) as exc:
        engine.publish_job("demo", job["id"], confirm=True)
    assert exc.value.code == "E_PUB_QUOTA"
    assert "换账号" in exc.value.hint
    assert "次日" in exc.value.hint


def test_conflict_and_duplicate_material_are_blocked():
    engine.seed_demo("demo")
    account_one, account_two = _account(0), _account(1)
    first = engine.create_job("demo", {
        "content_type": "video", "ref_id": _content(0), "account_id": account_one, "channel": "api",
        "scheduled_at": _today_at(9),
    }, allow_past=True)
    assert first["status"] == "draft"
    with pytest.raises(AppError) as conflict:
        engine.create_job("demo", {
            "content_type": "video", "ref_id": _content(1), "account_id": account_one, "channel": "api",
            "scheduled_at": _today_at(9, 10),
        }, allow_past=True)
    assert conflict.value.code == "E_PUB_CONFLICT"
    with pytest.raises(AppError) as duplicate:
        engine.create_job("demo", {
            "content_type": "video", "ref_id": _content(0), "account_id": account_one, "channel": "api",
            "scheduled_at": _today_at(11),
        }, allow_past=True)
    assert duplicate.value.code == "E_PUB_DUPLICATE"
    other = engine.create_job("demo", {
        "content_type": "video", "ref_id": _content(2), "account_id": account_two, "channel": "api",
        "scheduled_at": _today_at(9),
    }, allow_past=True)
    assert other["status"] == "draft"


def test_variant_check_requires_two_differences():
    engine.seed_demo("demo")
    account_id = _account(0)
    item1 = db.query_one("SELECT * FROM content_items WHERE workspace_id='demo' ORDER BY id LIMIT 1")
    item2 = db.query_one("SELECT * FROM content_items WHERE workspace_id='demo' ORDER BY id LIMIT 1 OFFSET 1")
    script1 = json.loads(item1["script_json"])
    script2 = json.loads(item2["script_json"])
    # 只有 visual 不同：hook 与 structure 都相同 -> 两处相同，相似度 0.96，应被拦
    script2["hook"] = script1["hook"]
    script2["structure"] = script1["structure"]
    script2["visual"] = "a different visual 02"
    db.execute("UPDATE content_items SET script_json = ? WHERE id = ?",
               (json.dumps(script2, ensure_ascii=False), item2["id"]))
    job1 = engine.create_job("demo", {
        "content_type": "video", "ref_id": item1["id"], "account_id": account_id, "channel": "api",
        "scheduled_at": _today_at(9),
    }, allow_past=True)
    engine.publish_job("demo", job1["id"], confirm=True)
    job2 = engine.create_job("demo", {
        "content_type": "video", "ref_id": item2["id"], "account_id": account_id, "channel": "api",
        "scheduled_at": _today_at(10),
    }, allow_past=True)
    pre = engine.precheck_job("demo", job2["id"])
    assert pre["pass"] is False
    assert any(v["code"] == "E_PUB_VARIANT" for v in pre["violations"]), pre["violations"]
    assert Decimal(pre["variant"]["similarity"]) >= Decimal("0.9")


def test_platform_403_not_retried_and_network_retried_once():
    engine.seed_demo("demo")
    account_one, account_two = _account(0), _account(1)
    job = engine.create_job("demo", {
        "content_type": "video", "ref_id": _content(3), "account_id": account_one, "channel": "api",
        "scheduled_at": _today_at(13),
    }, allow_past=True)
    with pytest.raises(AppError) as exc:
        engine.publish_job("demo", job["id"], confirm=True, simulate_error="spam_risk_too_many_posts")
    assert exc.value.code == "E_PUB_FORBIDDEN"
    assert exc.value.extra["platform_code"] == "spam_risk_too_many_posts"
    failed = engine._get_job("demo", job["id"])
    assert failed["status"] == "failed" and failed["error_code"] == "E_PUB_FORBIDDEN"
    with pytest.raises(AppError) as not_retryable:
        engine.retry_job("demo", job["id"], confirm=True)
    assert not_retryable.value.code == "E_PUB_NOT_RETRYABLE"

    net = engine.create_job("demo", {
        "content_type": "video", "ref_id": _content(4), "account_id": account_two, "channel": "api",
        "scheduled_at": _today_at(14),
    }, allow_past=True)
    with pytest.raises(AppError) as network:
        engine.publish_job("demo", net["id"], confirm=True, simulate_error="network")
    assert network.value.code == "E_PUB_NETWORK"
    assert engine._get_job("demo", net["id"])["meta"]["next_retry_at"]


def test_network_backoff_then_retry_succeeds(monkeypatch):
    engine.seed_demo("demo")
    account_id = _account(0)
    job = engine.create_job("demo", {
        "content_type": "video", "ref_id": _content(5), "account_id": account_id, "channel": "api",
        "scheduled_at": _today_at(15),
    }, allow_past=True)
    with pytest.raises(AppError):
        engine.publish_job("demo", job["id"], confirm=True, simulate_error="network")
    base = datetime.now().astimezone()
    monkeypatch.setattr(engine, "_now", lambda: base + timedelta(seconds=61))
    result = engine.retry_job("demo", job["id"], confirm=True)
    assert result["status"] == "live"
    row = engine._get_job("demo", job["id"])
    assert row["attempts"] == 2
    assert row["platform_ref"].startswith("SBX-")
    assert Path(result["evidence_path"]).exists()


def test_browser_channel_stops_before_final_click():
    engine.seed_demo("demo")
    account_id = _account(0)
    job = engine.create_job("demo", {
        "content_type": "video", "ref_id": _content(6), "account_id": account_id, "channel": "browser",
        "scheduled_at": _today_at(16),
    }, allow_past=True)
    result = engine.publish_job("demo", job["id"], confirm=True)
    assert result["status"] == "awaiting_confirm"
    assert "没有替你发布" in result["message"]
    assert engine._get_job("demo", job["id"])["platform_ref"] is None
    handoff = json.loads(Path(result["handoff_path"]).read_text(encoding="utf-8"))
    assert handoff["auto_click"] is False
    done = engine.mark_browser_done("demo", job["id"], "SBX-MANUAL-001")
    assert done["status"] == "live" and Path(done["evidence_path"]).exists()


def test_real_account_is_refused():
    db.execute(
        "INSERT INTO accounts (workspace_id, platform, handle, env_profile, status, is_test) "
        "VALUES ('demo','tiktok','real_shop_01','env-real','active',0)"
    )
    real_id = db.query_one("SELECT id FROM accounts WHERE handle='real_shop_01'")["id"]
    with pytest.raises(AppError) as exc:
        engine._account("demo", real_id)
    assert exc.value.code == "E_PUB_REAL_ACCOUNT"


def test_api_errors_dictionary_is_registered(client):
    body = client.get("/api/v1/m6/errors").get_json()
    assert body["ok"] is True
    codes = {item["code"] for item in body["data"]["platform_403"]}
    assert {"spam_risk_too_many_posts", "reached_active_user_cap",
            "unaudited_client_can_only_post_to_private_accounts"} <= codes
