"""B2B 票 03：生成草稿、双闸门、版本失效与放行。"""

from __future__ import annotations

import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings

DESCRIPTION = (
    "Aluminum frame camping chair with carry bag. Lightweight and foldable "
    "for camping fishing and balcony use. Supports up to 120 kg and folds to "
    "twelve centimeters thick. The package includes one chair one carry bag "
    "and one user guide."
)


def _store() -> str:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        row = conn.execute(
            "INSERT INTO cfg_stores (name, alias, country) VALUES ('上架测试店', %s, 'US') RETURNING id",
            ("B" + uuid.uuid4().hex[:6],),
        ).fetchone()
        conn.commit()
        return str(row[0])



@pytest.fixture()
def store() -> str:
    store_id = _store()
    yield store_id
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        conn.execute(
            "TRUNCATE lst_queue_items, lst_prechecks, lst_listing_versions, lst_listings CASCADE"
        )
        conn.execute("DELETE FROM cfg_stores WHERE id = %s", (store_id,))
        conn.commit()


def _product(client: TestClient, title: str = "Foldable Camping Chair Portable") -> str:
    categories = client.get("/api/v1/sourcing/categories").json()["items"]
    category = next(item for item in categories if item["path"] == "家居收纳")
    fields = {
        key: ("main.png" if key == "main_image" else ("520x480x120" if key == "dimensions" else "1"))
        for key in category["required_fields"]
    }
    fields["title"] = title
    response = client.post(
        "/api/v1/products",
        json={"title": title, "category_id": category["id"], "fields": fields},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _valid_changes(payload: dict) -> dict:
    attributes = dict(payload.get("attributes") or {})
    for key in payload.get("category_required") or []:
        attributes[key] = {"value": "1", "source": "manual", "confidence": 1.0}
    return {
        "title": "Foldable Camping Chair Portable Aluminum Outdoor",
        "description": DESCRIPTION,
        "bullets": [
            "Aluminum frame supports up to 120 kg",
            "Folds to 12 cm with carry bag",
            "Lightweight for camping and fishing",
        ],
        "keywords": "camping chair outdoor",
        "brand": "No Brand",
        "images": [{"width": 800, "height": 800}],
        "attributes": attributes,
        "skus": [{"sku": "CHAIR-BLK", "variant": "Black"}],
        "package": {"weight_g": 500, "dimensions": {"length": 520, "width": 480, "height": 120}},
        "compliance": {"dangerous": True, "battery": True, "carcinogen": True, "declaration": True},
        "platform_errors": [],
        "scheduled_at": None,
        "category_verified": False,
        "price_cents": 2490,
        "stock": 10,
    }


def test_generate_is_idempotent_per_store_product(api_client: TestClient, store: str) -> None:
    product = _product(api_client)
    first = api_client.post(
        "/api/v1/listings", json={"store_id": store, "product_id": product}
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "draft"
    assert body["version"] == 1
    assert body["reused"] is False

    second = api_client.post(
        "/api/v1/listings", json={"store_id": store, "product_id": product}
    )
    assert second.json()["reused"] is True
    assert second.json()["id"] == body["id"]


def test_generation_gate_records_violations_but_saves_draft(
    api_client: TestClient, store: str
) -> None:
    product = _product(api_client, title="Best 100% Camping Chair")
    response = api_client.post(
        "/api/v1/listings", json={"store_id": store, "product_id": product}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "draft"
    assert response.json()["payload"]["gate_violations"]


def test_version_bump_invalidates_old_precheck(api_client: TestClient, store: str) -> None:
    product = _product(api_client)
    listing = api_client.post(
        "/api/v1/listings", json={"store_id": store, "product_id": product}
    ).json()
    listing_id = listing["id"]

    first = api_client.post(f"/api/v1/listings/{listing_id}/precheck")
    assert first.status_code == 200
    assert first.json()["version"] == 1
    assert first.json()["hard_fail"] > 0

    wrong = api_client.patch(
        f"/api/v1/listings/{listing_id}",
        json={"version": 99, "changes": {}},
    )
    assert wrong.status_code == 409

    patched = api_client.patch(
        f"/api/v1/listings/{listing_id}",
        json={"version": 1, "changes": _valid_changes(listing["payload"])},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["version"] == 2

    stale = api_client.post(
        f"/api/v1/listings/{listing_id}/ready", json={"version": 1}
    )
    assert stale.status_code == 409

    second = api_client.post(f"/api/v1/listings/{listing_id}/precheck")
    assert second.status_code == 200
    assert second.json()["version"] == 2
    assert second.json()["hard_fail"] == 0, second.text

    ready = api_client.post(
        f"/api/v1/listings/{listing_id}/ready", json={"version": 2}
    )
    assert ready.status_code == 200, ready.text
    assert ready.json()["status"] == "ready"

    submitted = api_client.post(f"/api/v1/listings/{listing_id}/submit")
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "submitted"
    queue = api_client.get(f"/api/v1/listings/queue?store_id={store}").json()
    assert queue["total"] == 1

    synced = api_client.post(f"/api/v1/listings/{listing_id}/sync")
    assert synced.status_code == 200
    assert synced.json()["status"] == "online"


def test_submit_rejects_non_ready(api_client: TestClient, store: str) -> None:
    product = _product(api_client)
    listing = api_client.post(
        "/api/v1/listings", json={"store_id": store, "product_id": product}
    ).json()
    response = api_client.post(f"/api/v1/listings/{listing['id']}/submit")
    assert response.status_code == 409


def test_create_requires_store_and_product(api_client: TestClient) -> None:
    assert api_client.post("/api/v1/listings", json={}).status_code == 400
    assert api_client.post("/api/v1/listings", json={"store_id": "x"}).status_code == 400


def test_second_gate_blocks_manual_copy_edit(api_client: TestClient, store: str) -> None:
    product = _product(api_client)
    listing = api_client.post(
        "/api/v1/listings", json={"store_id": store, "product_id": product}
    ).json()
    api_client.patch(
        f"/api/v1/listings/{listing['id']}",
        json={"version": 1, "changes": _valid_changes(listing["payload"])},
    )
    first = api_client.post(f"/api/v1/listings/{listing['id']}/precheck")
    assert first.json()["passed"] is True
    api_client.patch(
        f"/api/v1/listings/{listing['id']}",
        json={"version": 2, "changes": {"title": "Best 100% Foldable Camping Chair Portable"}},
    )
    second = api_client.post(f"/api/v1/listings/{listing['id']}/precheck")
    assert second.status_code == 200
    assert second.json()["hard_fail"] == 0
    assert second.json()["gate_violations"]
    assert second.json()["passed"] is False
    ready = api_client.post(
        f"/api/v1/listings/{listing['id']}/ready", json={"version": 3}
    )
    assert ready.status_code == 422


def test_export_has_agreed_filename_and_columns(
    api_client: TestClient, store: str
) -> None:
    product = _product(api_client)
    api_client.post("/api/v1/listings", json={"store_id": store, "product_id": product})
    response = api_client.post(f"/api/v1/listings/export?store_id={store}")
    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert "W6v2_TikTok" in disposition
    assert "%E4%B8%8A%E6%9E%B6" in disposition  # “上架”
    header = response.text.splitlines()[0]
    assert header.count(",") == 7
