"""B1 票 06：1688 适配器四种失败翻译。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.domains.sourcing.api import get_adapter
from app.domains.sourcing.infrastructure.ali1688 import AdapterError
from tests.b1_support import create_candidate


class ErrorAdapter:
    def __init__(self, kind: str, message: str) -> None:
        self.kind = kind
        self.message = message

    def search(self, keyword: str) -> list[dict]:
        raise AdapterError(self.kind, self.message)

    def detail(self, external_id: str) -> dict:
        raise AdapterError(self.kind, self.message)


class EmptyAdapter:
    def search(self, keyword: str) -> list[dict]:
        return []

    def detail(self, external_id: str) -> dict:
        return {}


def _use(client: TestClient, adapter) -> None:
    client.app.dependency_overrides[get_adapter] = lambda: adapter


def test_not_configured_speaks_chinese(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/sourcing/offers/search", params={"keyword": "x"})
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "adapter.not_connected"
    assert "先连接 1688" in body["message"]


def test_auth_failed_is_translated(api_client: TestClient) -> None:
    _use(api_client, ErrorAdapter("auth_failed", "1688 授权失效，请重新连接"))
    response = api_client.get("/api/v1/sourcing/offers/search", params={"keyword": "x"})
    assert response.status_code == 503
    assert response.json()["code"] == "adapter.auth_failed"
    assert "授权失效" in response.json()["message"]


def test_rate_limited_is_429(api_client: TestClient) -> None:
    _use(api_client, ErrorAdapter("rate_limited", "请求过于频繁，请稍后再试"))
    response = api_client.get("/api/v1/sourcing/offers/search", params={"keyword": "x"})
    assert response.status_code == 429
    assert response.json()["code"] == "adapter.rate_limited"
    assert "稍后再试" in response.json()["message"]


def test_empty_result_is_not_an_error(api_client: TestClient) -> None:
    _use(api_client, EmptyAdapter())
    response = api_client.get("/api/v1/sourcing/offers/search", params={"keyword": "不存在"})
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["message"] == "这次没找到匹配货源"


def test_detail_falls_back_to_existing_fields_and_gaps(api_client: TestClient) -> None:
    candidate = create_candidate(api_client)
    _use(api_client, ErrorAdapter("not_connected", "1688 详情接口尚未接入"))
    response = api_client.get(f"/api/v1/sourcing/offers/{candidate['id']}")
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == candidate["title"]
    assert body["detail"] is None
    assert body["detail_missing_capabilities"] == ["1688 详情接口尚未接入"]
