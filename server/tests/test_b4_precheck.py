"""B4 票 03：本地 12 项预检、平台预检与授权。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.publish.application import service
from app.domains.publish.domain import rules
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


def _plan(conn, store, account, *, content_type="video", body=None, scheduled=None):
    return service.create_plan(
        conn,
        store_id=store,
        account_id=account,
        content_type=content_type,
        source_kind="manual",
        channel="sandbox",
        scheduled_at=scheduled or support.aligned(10),
        timezone_name="America/New_York",
        payload=body or support.payload(),
    )


def test_missing_store_is_bad_request(conn: psycopg.Connection) -> None:
    account = support.make_account(conn, support.make_store(conn))
    with pytest.raises(service.PublishBadRequest):
        service.create_plan(
            conn,
            store_id=None,
            account_id=account,
            content_type="video",
            source_kind="manual",
        )


def test_video_precheck_moves_to_prechecked(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    plan = _plan(conn, store, account)
    result = service.run_precheck(conn, uuid.UUID(plan["id"]))
    assert result["passed"] is True
    assert result["warnings"] == 0
    assert result["local_status"] == "prechecked"
    assert len(result["items"]) == 12
    row = conn.execute(
        "SELECT target_type, version, passed FROM lst_prechecks WHERE target_id = %s",
        (plan["id"],),
    ).fetchone()
    assert row == ("publish", 1, True)


def test_image_precheck_goes_straight_to_ready(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    plan = _plan(conn, store, account, content_type="image")
    result = service.run_precheck(conn, uuid.UUID(plan["id"]))
    assert result["local_status"] == "ready"


def test_confirm_items_warn_but_do_not_block(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    body = support.payload(product_id=None, cover_ok=False, hashtags=["#one"])
    plan = _plan(conn, store, account, content_type="image", body=body)
    result = service.run_precheck(conn, uuid.UUID(plan["id"]))
    assert result["passed"] is True
    assert result["warnings"] == 3
    assert result["local_status"] == "ready"


def test_platform_precheck_video_and_image_asymmetry(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    video = _plan(conn, store, account)
    service.run_precheck(conn, uuid.UUID(video["id"]))
    result = service.platform_precheck(conn, uuid.UUID(video["id"]))
    assert result["passed"] is True
    assert "原文未改写" in result["raw_text"]
    assert service.plan_detail(conn, uuid.UUID(video["id"]))["local_status"] == "ready"

    image = _plan(conn, store, account, content_type="image")
    service.run_precheck(conn, uuid.UUID(image["id"]))
    with pytest.raises(service.PublishInvalid):
        service.platform_precheck(conn, uuid.UUID(image["id"]))


def test_platform_precheck_fails_without_media(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    plan = _plan(conn, store, account, body=support.payload(media=[]))
    service.run_precheck(conn, uuid.UUID(plan["id"]))
    result = service.platform_precheck(conn, uuid.UUID(plan["id"]))
    assert result["passed"] is False
    assert "成片" in result["raw_text"] or "媒体" in result["raw_text"]


def test_authorize_requires_check_platform_and_version(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    plan = _plan(conn, store, account)
    plan_id = uuid.UUID(plan["id"])
    service.run_precheck(conn, plan_id)
    with pytest.raises(service.PublishConflict):
        service.authorize(
            conn, plan_id=plan_id, version=1, acknowledged=True, authorized_by="运营A"
        )
    service.platform_precheck(conn, plan_id)
    with pytest.raises(service.PublishInvalid):
        service.authorize(
            conn, plan_id=plan_id, version=1, acknowledged=False, authorized_by="运营A"
        )
    authorized = service.authorize(
        conn, plan_id=plan_id, version=1, acknowledged=True, authorized_by="运营A"
    )
    assert authorized["local_status"] == "authorized"
    assert authorized["authorization"]["version"] == 1
    assert authorized["authorization"]["authorized_by"] == "运营A"


def test_expired_platform_precheck_cannot_authorize(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    plan = _plan(conn, store, account)
    plan_id = uuid.UUID(plan["id"])
    service.run_precheck(conn, plan_id)
    detail = {
        "version": 1,
        "passed": True,
        "raw_text": "SIM stale",
        "valid_until": "2000-01-01T00:00:00+00:00",
    }
    conn.execute(
        """
        INSERT INTO pub_events (plan_id, event, detail)
        VALUES (%s, 'publish.platform_prechecked', %s::jsonb)
        """,
        (plan_id, json.dumps(detail)),
    )
    conn.execute("UPDATE pub_plans SET local_status = 'ready' WHERE id = %s", (plan_id,))
    with pytest.raises(service.PublishInvalid) as caught:
        service.authorize(
            conn, plan_id=plan_id, version=1, acknowledged=True, authorized_by="运营A"
        )
    assert "过期" in str(caught.value)


def _authorized_image(conn):
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    plan = _plan(conn, store, account, content_type="image")
    plan_id = uuid.UUID(plan["id"])
    service.run_precheck(conn, plan_id)
    service.authorize(conn, plan_id=plan_id, version=1, acknowledged=True, authorized_by="运营A")
    return store, account, plan_id


def _assert_invalidated(conn, plan_id):
    detail = service.plan_detail(conn, plan_id)
    assert detail["local_status"] == "ready"
    assert detail["version"] == 2
    events = [event["event"] for event in detail["events"]]
    assert "publish.authorization_invalidated" in events


def test_change_copy_invalidates(conn: psycopg.Connection) -> None:
    _, _, plan_id = _authorized_image(conn)
    service.update_plan(conn, plan_id=plan_id, version=1, changes={"copy": "new copy"})
    _assert_invalidated(conn, plan_id)


def test_change_schedule_invalidates(conn: psycopg.Connection) -> None:
    _, _, plan_id = _authorized_image(conn)
    service.update_plan(
        conn,
        plan_id=plan_id,
        version=1,
        changes={"scheduled_at": support.aligned(30)},
    )
    _assert_invalidated(conn, plan_id)


def test_change_account_invalidates(conn: psycopg.Connection) -> None:
    store, _, plan_id = _authorized_image(conn)
    second = support.make_account(conn, store)
    service.update_plan(conn, plan_id=plan_id, version=1, changes={"account_id": str(second)})
    _assert_invalidated(conn, plan_id)


def test_precheck_value_change_invalidates(conn: psycopg.Connection) -> None:
    _, account, plan_id = _authorized_image(conn)
    conn.execute(
        "UPDATE cfg_accounts SET auth_status = 'expired' WHERE id = %s", (account,)
    )
    result = service.run_precheck(conn, plan_id)
    assert result["passed"] is False
    detail = service.plan_detail(conn, plan_id)
    assert detail["local_status"] == "ready"
    assert detail["version"] == 2
    reasons = [
        event["detail"].get("reasons")
        for event in detail["events"]
        if event["event"] == "publish.authorization_invalidated"
    ]
    assert ["预检重跑后计划值变化"] in reasons


def test_read_only_does_not_invalidate(conn: psycopg.Connection) -> None:
    store, _, plan_id = _authorized_image(conn)
    service.plan_detail(conn, plan_id)
    service.list_plans(conn, store)
    detail = service.plan_detail(conn, plan_id)
    assert detail["local_status"] == "authorized"
    assert detail["version"] == 1


def test_revoke_returns_to_ready(conn: psycopg.Connection) -> None:
    _, _, plan_id = _authorized_image(conn)
    detail = service.revoke_authorization(conn, plan_id)
    assert detail["local_status"] == "ready"


def test_precheck_items_match_rules() -> None:
    items = rules.run_prechecks(
        {
            "content_type": "video",
            "store_ok": True,
            "account_ok": True,
            "product_id": "p",
            "media": [{"present": True, "checksum_ok": True}],
            "cover_ok": True,
            "copy": "text",
            "hashtags": ["#a", "#b", "#c"],
            "music": "none",
            "disclosure": "none",
            "ai_label": "no",
            "scheduled_at": support.aligned(5),
            "timezone": "UTC",
        }
    )
    assert [item["id"] for item in items] == [key for key, _, _ in rules.PRECHECK_ITEMS]
