"""B2 票 04：选品定价 8 条接口。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domains.pricing.api import FX_ENV


def _product(client: TestClient) -> str:
    response = client.post(
        "/api/v1/products",
        json={"title": "API 定价商品", "fields": {"title": "API 定价商品"}},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_cost_card_read_write(api_client: TestClient) -> None:
    product_id = _product(api_client)
    missing = api_client.get(f"/api/v1/pricing/costs/{product_id}")
    assert missing.status_code == 200
    assert missing.json()["costs"] is None
    assert "未录入" in missing.json()["message"]

    saved = api_client.put(
        f"/api/v1/pricing/costs/{product_id}",
        json={
            "purchase": "72.00",
            "first_leg": "7.20",
            "last_leg": "2.00",
            "billable_weight": "1.000",
            "weight_basis": "实重",
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["purchase"] == "72.00"
    assert body["landed_cost"] == "81.20"
    fetched = api_client.get(f"/api/v1/pricing/costs/{product_id}").json()
    assert fetched["landed_cost"] == "81.20"


def test_market_input_read_write(api_client: TestClient) -> None:
    product_id = _product(api_client)
    empty = api_client.get(f"/api/v1/pricing/market-inputs/{product_id}")
    assert empty.status_code == 200
    assert empty.json()["market_input"] is None
    assert "未录入" in empty.json()["message"]
    saved = api_client.put(
        f"/api/v1/pricing/market-inputs/{product_id}",
        json={
            "market_price": "30.00",
            "category_fee_rate": "0.06",
            "same_sku_supply": 0,
            "price_band": "1",
            "review_barrier": "1",
            "visual_score": "100",
            "scene_count": 10,
            "pain_keywords": ["a"] * 10,
            "source": {"manual": True},
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["market_input"]["market_price"] == "30.00"


def test_rates_unavailable_without_env(api_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FX_ENV, raising=False)
    assert api_client.get("/api/v1/pricing/rates").status_code == 503


def test_run_and_decision_endpoints(api_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FX_ENV, "7.2")
    product_id = _product(api_client)
    api_client.put(
        f"/api/v1/pricing/costs/{product_id}",
        json={"purchase": "72.00", "first_leg": "7.20", "last_leg": "2.00", "billable_weight": "1"},
    )
    api_client.put(
        f"/api/v1/pricing/market-inputs/{product_id}",
        json={
            "market_price": "30.00",
            "category_fee_rate": "0.06",
            "same_sku_supply": 0,
            "price_band": "1",
            "review_barrier": "1",
            "visual_score": "100",
            "scene_count": 10,
            "pain_keywords": ["a"] * 10,
            "source": {"manual": True},
        },
    )
    rates = api_client.get("/api/v1/pricing/rates")
    assert rates.status_code == 200
    assert rates.json()["rate"] == "7.2"

    created = api_client.post("/api/v1/pricing/runs", json={})
    assert created.status_code == 200, created.text
    run = created.json()
    assert run["reused"] is False
    assert run["product_count"] == 1

    again = api_client.post("/api/v1/pricing/runs", json={})
    assert again.json()["reused"] is True
    assert again.json()["run_id"] == run["run_id"]

    detail = api_client.get(f"/api/v1/pricing/runs/{run['run_id']}")
    assert detail.status_code == 200
    items = detail.json()["items"]
    assert len(items) == 1
    assert items[0]["verdict"] in ("worth", "watch", "pass")

    decision = api_client.get(f"/api/v1/pricing/decisions/{product_id}")
    assert decision.status_code == 200
    assert decision.json()["verdict"] == items[0]["verdict"]
    assert decision.json()["detail"]["costs"]


def test_unknown_product_is_404(api_client: TestClient) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert api_client.get(f"/api/v1/pricing/costs/{missing}").status_code == 404
