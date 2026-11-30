"""B1 测试小工具：候选、类目、档案。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient


def digits(length: int = 10) -> str:
    return str(uuid.uuid4().int)[:length]


def add_offers(client: TestClient, items: list[dict]) -> dict:
    response = client.post("/api/v1/sourcing/offers", json={"items": items})
    assert response.status_code == 200, response.text
    return response.json()


def create_candidate(client: TestClient, **overrides) -> dict:
    item = {
        "external_id": digits(),
        "title": "收纳盒",
        "source_type": "ali1688",
        "raw_payload": {"title": "收纳盒", "price": "12.00"},
    }
    item.update(overrides)
    result = add_offers(client, [item])
    assert result["added"] == 1, result
    return {**item, "id": result["items"][0]["id"]}


def category_id(client: TestClient, path: str | None = None) -> str:
    items = client.get("/api/v1/sourcing/categories").json()["items"]
    if path is None:
        return items[0]["id"]
    for item in items:
        if item["path"] == path:
            return item["id"]
    raise AssertionError(f"类目 {path} 不存在")


def category_fields(client: TestClient, path: str | None = None) -> list[str]:
    items = client.get("/api/v1/sourcing/categories").json()["items"]
    for item in items:
        if path is None or item["path"] == path:
            return item["required_fields"]
    raise AssertionError("类目不存在")


def create_product(client: TestClient, **overrides) -> dict:
    body = {"title": "档案商品", "fields": {"title": "档案商品"}}
    body.update(overrides)
    response = client.post("/api/v1/products", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def full_fields(required: list[str]) -> dict[str, str]:
    return {key: ("1" if key != "main_image" else "main.png") for key in required}
