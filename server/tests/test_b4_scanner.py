"""B4 票 04：30 秒扫描、漏发、失败不重试与三轨。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from app.config import load_settings
from app.domains.publish.application import service
from tests import b4_support as support


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _authorized(conn, *, content_type="video", channel="sandbox", scheduled=None):
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    plan_id = support.make_plan(
        conn,
        store,
        account,
        content_type=content_type,
        channel=channel,
        scheduled_at=scheduled,
    )
    support.authorize_plan(conn, plan_id)
    return store, plan_id


def test_scan_publishes_due_video_once(conn: psycopg.Connection) -> None:
    now = datetime.now(timezone.utc)
    _, plan_id = _authorized(conn, scheduled=now - timedelta(seconds=10))
    first = service.scan_due(conn, now)
    assert first == {"processed": 1, "published": 1, "missed": 0}

    detail = service.receipt(conn, plan_id)
    assert detail["platform_post_id"].startswith("SBX-")
    assert detail["simulated"] is True
    assert "不是真实平台帖子" in detail["note"]
    plan = service.plan_detail(conn, plan_id)
    assert plan["local_status"] == "published"
    assert plan["remote_status"] == "success"

    second = service.scan_due(conn, now)
    assert second == {"processed": 0, "published": 0, "missed": 0}


def test_missed_plan_is_marked_without_moving_time_or_receipt(conn: psycopg.Connection) -> None:
    now = datetime.now(timezone.utc)
    scheduled = now - timedelta(minutes=5)
    _, plan_id = _authorized(conn, scheduled=scheduled)
    result = service.scan_due(conn, now)
    assert result == {"processed": 1, "published": 0, "missed": 1}

    plan = service.plan_detail(conn, plan_id)
    assert plan["local_status"] == "missed"
    assert datetime.fromisoformat(plan["scheduled_at"]) == scheduled
    assert plan["receipt"] is None
    missed_events = [event for event in plan["events"] if event["event"] == "publish.missed"]
    assert missed_events
    # AC-12：配额来源仍是「待补」，漏发不占配额。
    assert service.tracks(conn)["quota"]["source"] == "待补"


def test_image_sandbox_lands_to_verify(conn: psycopg.Connection) -> None:
    now = datetime.now(timezone.utc) - timedelta(seconds=10)
    _, plan_id = _authorized(conn, content_type="image", scheduled=now)
    service.scan_due(conn, datetime.now(timezone.utc))
    plan = service.plan_detail(conn, plan_id)
    assert plan["local_status"] == "to_verify"
    assert plan["remote_status"] == "to_verify"
    status = service.query_status(conn, plan_id)
    assert status["remote_status"] == "to_verify"
    assert "人工" in status["note"]


def test_browser_track_creates_handoff_and_needs_url(conn: psycopg.Connection) -> None:
    now = datetime.now(timezone.utc) - timedelta(seconds=10)
    _, plan_id = _authorized(conn, content_type="image", channel="browser", scheduled=now)
    service.scan_due(conn, datetime.now(timezone.utc))
    plan = service.plan_detail(conn, plan_id)
    assert plan["local_status"] == "to_verify"
    assert plan["handoff"]["instruction"]
    assert plan["receipt"] is None

    with pytest.raises(service.PublishBadRequest):
        service.handoff_return(conn, plan_id=plan_id, post_url="  ")

    filled = service.handoff_return(
        conn, plan_id=plan_id, post_url="https://www.tiktok.com/@shop/video/123"
    )
    assert filled["local_status"] == "published"
    assert filled["remote_status"] == "success"
    assert filled["handoff"]["filled_post_url"].endswith("/123")


def test_real_channel_fails_without_switching_to_sandbox(conn: psycopg.Connection) -> None:
    now = datetime.now(timezone.utc) - timedelta(seconds=10)
    _, plan_id = _authorized(conn, channel="real", scheduled=now)
    service.scan_due(conn, datetime.now(timezone.utc))
    plan = service.plan_detail(conn, plan_id)
    assert plan["local_status"] == "failed"
    assert plan["channel"] == "real"
    assert plan["receipt"] is None
    assert plan["remote_status"] == "not_submitted"


def test_reschedule_missed_returns_to_ready(conn: psycopg.Connection) -> None:
    now = datetime.now(timezone.utc)
    _, plan_id = _authorized(conn, scheduled=now - timedelta(minutes=5))
    service.scan_due(conn, now)
    detail = service.reschedule(
        conn,
        plan_id=plan_id,
        scheduled_at=support.aligned(60),
        timezone_name="America/New_York",
    )
    assert detail["local_status"] == "ready"
    assert detail["version"] == 2


def test_publish_now_executes_immediately(conn: psycopg.Connection) -> None:
    now = datetime.now(timezone.utc) + timedelta(hours=1)
    _, plan_id = _authorized(conn, scheduled=now)
    detail = service.publish_now(conn, plan_id)
    assert detail["local_status"] == "published"
    assert detail["receipt"]["simulated"] is True


def test_tracks_lists_three_tracks_and_two_gaps(conn: psycopg.Connection) -> None:
    tracks = service.tracks(conn)
    assert {item["key"] for item in tracks["items"]} == {"real", "sandbox", "browser"}
    assert tracks["items"][0]["available"] is False
    assert len(tracks["gaps"]) == 3


def test_list_puts_missed_first(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    normal = support.make_plan(
        conn, store, account, scheduled_at=datetime.now(timezone.utc) + timedelta(hours=2)
    )
    missed = support.make_plan(
        conn,
        store,
        account,
        scheduled_at=datetime.now(timezone.utc) - timedelta(hours=1),
        local_status="missed",
    )
    include = support.make_plan(
        conn, store, account, scheduled_at=datetime.now(timezone.utc) + timedelta(hours=3)
    )
    items = service.list_plans(conn, store)["items"]
    assert items[0]["id"] == str(missed)
    assert {item["id"] for item in items} == {str(normal), str(missed), str(include)}
