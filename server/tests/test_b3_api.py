"""B3 接口层：18 条路由的关键路径与错误映射。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import load_settings
from tests import b3_support as support


@pytest.fixture()
def client() -> Iterator[TestClient]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    connection.close()
    with TestClient(create_app(), raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def _setup(conn: psycopg.Connection):
    store = support.make_store(conn)
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    conn.commit()
    return store, product, files


def test_collect_list_and_dedupe_api(client: TestClient) -> None:
    payload = {
        "channel": "tiktok",
        "targets": "收纳",
        "connected": True,
        "samples": [
            {
                "external_id": "v1",
                "author": "作者A",
                "fingerprint": "00000000000000ff",
                "duration_sec": "30",
                "metrics": {"likes": 10},
            }
        ],
    }
    collected = client.post("/api/v1/content/samples/collect", json=payload)
    assert collected.status_code == 200, collected.text
    assert collected.json()["counts"]["kept"] == 1

    listing = client.get("/api/v1/content/samples", params={"channel": "tiktok"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["status"] == "kept"

    dedupe = client.post("/api/v1/content/samples/dedupe", json={"channel": "tiktok"})
    assert dedupe.status_code == 200
    assert dedupe.json()["counts"]["kept"] == 1


def test_collect_boundary_returns_400(client: TestClient) -> None:
    response = client.post(
        "/api/v1/content/samples/collect",
        json={"channel": "tiktok", "targets": "a\nb\nc\nd\ne\nf", "connected": True, "samples": []},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "request.invalid"


def test_set_generate_handoff_api(client: TestClient, conn: psycopg.Connection) -> None:
    store, product, files = _setup(conn)
    thread = support.thread_for(conn, product)
    created = client.post(
        "/api/v1/content/sets",
        json={
            "product_id": str(product),
            "store_id": str(store),
            "copyright": "own",
            "copyright_note": "自有拍摄",
            "assets": [support.asset_payload(file) for file in files],
        },
    )
    assert created.status_code == 200, created.text
    set_id = created.json()["id"]

    generated = client.post(
        f"/api/v1/content/sets/{set_id}/assets",
        json={
            "actions": [
                {
                    "kind": "generate",
                    "base_fingerprint": "base-api-1",
                    "style_thread": thread,
                    "ratio": "1:1",
                }
            ]
        },
    )
    assert generated.status_code == 200, generated.text
    assert generated.json()["results"][0]["placeholder"] is True

    again = client.post(
        f"/api/v1/content/sets/{set_id}/assets",
        json={
            "actions": [
                {
                    "kind": "generate",
                    "base_fingerprint": "base-api-1",
                    "style_thread": thread,
                }
            ]
        },
    )
    assert again.status_code == 409

    handoff = client.post(
        f"/api/v1/content/sets/{set_id}/handoff",
        json={"store_id": str(store), "account_id": str(uuid.uuid4())},
    )
    assert handoff.status_code == 200, handoff.text
    assert handoff.json()["already_handed_off"] is False
    second = client.post(
        f"/api/v1/content/sets/{set_id}/handoff",
        json={"store_id": str(store), "account_id": str(uuid.uuid4())},
    )
    assert second.status_code == 200
    assert second.json()["already_handed_off"] is True


def test_production_flow_api(client: TestClient, conn: psycopg.Connection) -> None:
    store, product, _ = _setup(conn)
    created = client.post(
        "/api/v1/content/productions",
        json={
            "store_id": str(store),
            "product_id": str(product),
            "duration_sec": "30",
            "ratio": "9:16",
        },
    )
    assert created.status_code == 200, created.text
    production_id = created.json()["id"]

    assert client.post(
        f"/api/v1/content/productions/{production_id}/direction",
        json={"direction": {"id": "d1"}},
    ).status_code == 200
    assert client.post(
        f"/api/v1/content/productions/{production_id}/prompt",
        json={"text": "提示词 v1", "reason": "首版"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/content/productions/{production_id}/qc",
        json={"must_fix": [], "confirmed_by": "质检员"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/content/productions/{production_id}/generate",
        json={"external_link": None, "points": 0},
    ).status_code == 200

    rejected = client.post(
        f"/api/v1/content/productions/{production_id}/return",
        json={
            "duration_sec": "33",
            "width": 1080,
            "height": 1920,
            "ratio": "9:16",
            "watermark": "none",
        },
    )
    assert rejected.status_code == 200
    assert rejected.json()["accepted"] is False
    assert rejected.json()["rework_count"] == 1

    trace = client.get(f"/api/v1/content/productions/{production_id}/trace")
    assert trace.status_code == 200
    assert len(trace.json()["events"]) >= 5
