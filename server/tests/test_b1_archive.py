"""B1 票 04：建档、档案、证据、素材、变体（AC-05~AC-08、AC-10、AC-13）。"""

from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from tests.b1_support import (
    category_fields,
    category_id,
    create_candidate,
    create_product,
    digits,
    full_fields,
)


def _archive(client: TestClient, candidate_id: str, *, price: int = 1999) -> dict:
    response = client.post(
        f"/api/v1/sourcing/offers/{candidate_id}/archive",
        json={
            "assets": [
                {
                    "role": "main",
                    "license_note": "供货商授权",
                    "fingerprint": "fp-main-1",
                }
            ],
            "variants": [
                {
                    "variant_name": "默认款",
                    "merchant_sku": "SKU-1",
                    "stock": 5,
                    "price_cents": price,
                }
            ],
        },
    )
    return {"status": response.status_code, "body": response.json()}


def _count(table: str) -> int:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_archive_creates_product_evidence_assets_variants(api_client: TestClient) -> None:
    candidate = create_candidate(api_client, raw_payload={"title": "收纳盒", "price": "12.00"})

    result = _archive(api_client, candidate["id"])
    assert result["status"] == 200, result["body"]
    product = result["body"]["product"]
    assert product["evidence"]["title"][0]["source_type"] == "ali1688"
    assert product["assets"]
    assert product["variants"]

    offer = api_client.get(f"/api/v1/sourcing/offers/{candidate['id']}").json()
    assert offer["decision"] == "converted"
    assert offer["raw_payload"]["price"] == "12.00"


def test_archive_failure_rolls_back_everything(api_client: TestClient) -> None:
    candidate = create_candidate(api_client)
    products_before = _count("prd_products")

    result = _archive(api_client, candidate["id"], price=-1)
    assert result["status"] == 400
    assert _count("prd_products") == products_before
    assert _count("prd_field_evidence") == 0
    offer = api_client.get(f"/api/v1/sourcing/offers/{candidate['id']}").json()
    assert offer["decision"] == "to_compare"


def test_completeness_follows_category_and_is_pending_without_one(api_client: TestClient) -> None:
    household = category_id(api_client, "家居收纳")
    kitchen = category_id(api_client, "厨房用品")
    fields = full_fields(category_fields(api_client, "家居收纳"))

    no_category = create_product(api_client, title="无类目")
    assert no_category["completeness"] is None
    assert no_category["completeness_label"] == "待补"

    product = create_product(
        api_client, title="家居商品", category_id=household, fields=fields
    )
    assert product["completeness"] == 100

    changed = api_client.patch(
        f"/api/v1/products/{product['id']}", json={"category_id": kitchen}
    )
    assert changed.status_code == 200
    assert changed.json()["completeness"] < 100


def test_readiness_conflict_shows_attention(api_client: TestClient) -> None:
    household = category_id(api_client, "家居收纳")
    product = create_product(
        api_client,
        title="缺主图商品",
        category_id=household,
        status="ready",
        fields={"title": "缺主图商品", "cost_cents": "100"},
    )
    detail = api_client.get(f"/api/v1/products/{product['id']}").json()
    assert detail["readiness"] == "bad"
    assert detail["needs_attention"] is True
    assert detail["readiness_label"] == "差"
    missing = {gap["field_key"] for gap in detail["gaps"]}
    assert "main_image" in missing

    listing = api_client.get(
        "/api/v1/products", params={"tab": "attention", "page_size": 100}
    ).json()
    assert product["id"] in {item["id"] for item in listing["items"]}


def test_evidence_is_append_only_and_queryable(api_client: TestClient) -> None:
    product = create_product(api_client, title="证据商品")
    first = api_client.get(f"/api/v1/products/{product['id']}/evidence").json()
    assert first["evidence"]["title"][0]["source_type"] == "manual"
    assert first["evidence"]["title"][0]["value_path"] == "$.title"
    assert first["evidence"]["title"][0]["collected_at"]

    api_client.patch(f"/api/v1/products/{product['id']}", json={"title": "证据商品-改"})
    second = api_client.get(f"/api/v1/products/{product['id']}/evidence").json()
    assert len(second["evidence"]["title"]) == 2
    assert second["evidence"]["title"][0]["value_raw"] == "证据商品-改"


def test_asset_is_deduplicated(api_client: TestClient) -> None:
    product = create_product(api_client)
    payload = {
        "role": "main",
        "license_note": "供货商授权",
        "fingerprint": "same-fp",
    }
    first = api_client.post(f"/api/v1/products/{product['id']}/assets", json=payload)
    assert first.status_code == 200
    assert first.json()["deduplicated"] is False

    second = api_client.post(f"/api/v1/products/{product['id']}/assets", json=payload)
    assert second.status_code == 200
    assert second.json()["deduplicated"] is True
    assert second.json()["message"] == "已判重"

    detail = api_client.get(f"/api/v1/products/{product['id']}").json()
    assert len(detail["assets"]) == 1


def test_variant_limit_and_replacement(api_client: TestClient) -> None:
    product = create_product(api_client)
    variants = [
        {"variant_name": f"款{i}", "price_cents": 1000 + i} for i in range(20)
    ]
    ok = api_client.put(f"/api/v1/products/{product['id']}/variants", json={"items": variants})
    assert ok.status_code == 200
    assert len(ok.json()["items"]) == 20

    too_many = api_client.put(
        f"/api/v1/products/{product['id']}/variants",
        json={"items": variants + [{"variant_name": "第21", "price_cents": 1}]},
    )
    assert too_many.status_code == 422
    assert "20" in too_many.json()["message"]


def test_status_only_validates_value(api_client: TestClient) -> None:
    product = create_product(api_client)
    bad = api_client.patch(
        f"/api/v1/products/{product['id']}/status", json={"status": "unknown"}
    )
    assert bad.status_code == 400

    ok = api_client.patch(
        f"/api/v1/products/{product['id']}/status", json={"status": "ready"}
    )
    assert ok.status_code == 200
    assert ok.json()["status_label"] == "可上架"


def test_cross_store_has_no_effect_on_archive_list(api_client: TestClient) -> None:
    create_product(api_client, title="跨店商品")
    plain = api_client.get("/api/v1/products", params={"page_size": 100}).json()
    scoped = api_client.get(
        "/api/v1/products", params={"page_size": 100, "store_id": "ignored"}
    ).json()
    assert plain["total"] == scoped["total"] == 1
    assert "store_id" not in plain["items"][0]
