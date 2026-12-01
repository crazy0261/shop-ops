"""B4 接口层：15 条路由的关键路径。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import load_settings
from tests import b4_support as support


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(create_app(), raise_server_exceptions=False) as test_client:
        yield test_client


def _setup(conn):
    store = support.make_store(conn)
    account = support.make_account(conn, store)
    conn.commit()
    return store, account


def _create(client: TestClient, store, account, *, content_type="image", channel="sandbox"):
    return client.post(
        "/api/v1/publish/plans",
        json={
            "store_id": str(store),
            "account_id": str(account),
            "content_type": content_type,
            "source_kind": "manual",
            "channel": channel,
            "scheduled_at": support.aligned(10).isoformat(),
            "timezone": "America/New_York",
            "payload": support.payload(),
        },
    )


def test_missing_store_returns_400(client: TestClient, conn: psycopg.Connection) -> None:
    _, account = _setup(conn)
    response = client.post(
        "/api/v1/publish/plans",
        json={
            "store_id": "",
            "account_id": str(account),
            "content_type": "image",
            "source_kind": "manual",
        },
    )
    assert response.status_code == 400


def test_image_flow_to_published(client: TestClient, conn: psycopg.Connection) -> None:
    store, account = _setup(conn)
    created = _create(client, store, account)
    assert created.status_code == 200, created.text
    plan_id = created.json()["id"]
    assert created.json()["local_status"] == "draft"

    precheck = client.post(f"/api/v1/publish/plans/{plan_id}/precheck")
    assert precheck.status_code == 200, precheck.text
    assert precheck.json()["passed"] is True
    assert precheck.json()["local_status"] == "ready"

    authorized = client.post(
        f"/api/v1/publish/plans/{plan_id}/authorize",
        json={"version": 1, "acknowledged": True, "authorized_by": "运营A"},
    )
    assert authorized.status_code == 200, authorized.text
    assert authorized.json()["local_status"] == "authorized"

    published = client.post(f"/api/v1/publish/plans/{plan_id}/publish-now")
    assert published.status_code == 200, published.text
    assert published.json()["local_status"] == "to_verify"
    assert published.json()["receipt"]["simulated"] is True

    receipt = client.get(f"/api/v1/publish/plans/{plan_id}/receipt")
    assert receipt.status_code == 200
    assert receipt.json()["platform_post_id"].startswith("SBX-")

    listing = client.get("/api/v1/publish/plans", params={"store_id": str(store)})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["remote_status"] == "to_verify"


def test_authorize_requires_ack(client: TestClient, conn: psycopg.Connection) -> None:
    store, account = _setup(conn)
    plan_id = _create(client, store, account).json()["id"]
    client.post(f"/api/v1/publish/plans/{plan_id}/precheck")
    response = client.post(
        f"/api/v1/publish/plans/{plan_id}/authorize",
        json={"version": 1, "acknowledged": False, "authorized_by": "运营A"},
    )
    assert response.status_code == 422


def test_published_plan_patch_is_409(client: TestClient, conn: psycopg.Connection) -> None:
    store, account = _setup(conn)
    plan_id = _create(client, store, account).json()["id"]
    client.post(f"/api/v1/publish/plans/{plan_id}/precheck")
    client.post(
        f"/api/v1/publish/plans/{plan_id}/authorize",
        json={"version": 1, "acknowledged": True, "authorized_by": "运营A"},
    )
    client.post(f"/api/v1/publish/plans/{plan_id}/publish-now")
    response = client.patch(
        f"/api/v1/publish/plans/{plan_id}",
        json={"version": 1, "changes": {"copy": "new"}},
    )
    assert response.status_code == 409


def test_browser_handoff_return_api(client: TestClient, conn: psycopg.Connection) -> None:
    store, account = _setup(conn)
    plan_id = _create(client, store, account, channel="browser").json()["id"]
    client.post(f"/api/v1/publish/plans/{plan_id}/precheck")
    client.post(
        f"/api/v1/publish/plans/{plan_id}/authorize",
        json={"version": 1, "acknowledged": True, "authorized_by": "运营A"},
    )
    client.post(f"/api/v1/publish/plans/{plan_id}/publish-now")

    missing = client.post(
        f"/api/v1/publish/plans/{plan_id}/handoff-return", json={"post_url": ""}
    )
    assert missing.status_code == 400

    filled = client.post(
        f"/api/v1/publish/plans/{plan_id}/handoff-return",
        json={"post_url": "https://www.tiktok.com/@shop/video/42"},
    )
    assert filled.status_code == 200, filled.text
    assert filled.json()["local_status"] == "published"


def test_tracks_and_export(client: TestClient, conn: psycopg.Connection) -> None:
    store, account = _setup(conn)
    _create(client, store, account)
    tracks = client.get("/api/v1/publish/tracks")
    assert tracks.status_code == 200
    assert len(tracks.json()["items"]) == 3
    assert tracks.json()["quota"]["source"] == "待补"

    exported = client.post("/api/v1/publish/export", params={"store_id": str(store)})
    assert exported.status_code == 200
    assert "计划号" in exported.text


def test_video_platform_precheck_endpoint(client: TestClient, conn: psycopg.Connection) -> None:
    store, account = _setup(conn)
    plan_id = _create(client, store, account, content_type="video").json()["id"]
    client.post(f"/api/v1/publish/plans/{plan_id}/precheck")
    platform = client.post(f"/api/v1/publish/plans/{plan_id}/platform-precheck")
    assert platform.status_code == 200
    assert platform.json()["passed"] is True
    assert "原文未改写" in platform.json()["raw_text"]

    authorized = client.post(
        f"/api/v1/publish/plans/{plan_id}/authorize",
        json={"version": 1, "acknowledged": True, "authorized_by": "运营A"},
    )
    assert authorized.status_code == 200
    published = client.post(f"/api/v1/publish/plans/{plan_id}/publish-now")
    assert published.json()["local_status"] == "published"
