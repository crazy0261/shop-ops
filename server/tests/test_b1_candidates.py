"""B1 票 03：候选池搜索 / 入池 / 决策（AC-01~AC-04）。"""

from __future__ import annotations

import time

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.domains.sourcing.api import get_adapter
from app.domains.sourcing.infrastructure.ali1688 import AdapterError
from tests.b1_support import add_offers, create_candidate, digits


class FakeAdapter:
    def __init__(self, items=None, error: AdapterError | None = None) -> None:
        self.items = items or []
        self.error = error
        self.calls = 0

    def search(self, keyword: str) -> list[dict]:
        self.calls += 1
        if self.error:
            raise self.error
        return self.items

    def detail(self, external_id: str) -> dict:
        if self.error:
            raise self.error
        return {"external_id": external_id, "weight_g": None}


def _use_adapter(client: TestClient, adapter) -> None:
    client.app.dependency_overrides[get_adapter] = lambda: adapter


def _count_candidates() -> int:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        return conn.execute("SELECT count(*) FROM src_candidates").fetchone()[0]


def test_search_is_read_only(api_client: TestClient) -> None:
    create_candidate(api_client)
    before = _count_candidates()
    _use_adapter(
        api_client,
        FakeAdapter(items=[{"external_id": "123456", "title": "搜索结果一"}]),
    )

    response = api_client.get("/api/v1/sourcing/offers/search", params={"keyword": "收纳"})
    assert response.status_code == 200
    assert response.json()["read_only"] is True
    assert len(response.json()["items"]) == 1
    assert _count_candidates() == before


def test_search_without_connection_reports_not_connected(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/sourcing/offers/search", params={"keyword": "收纳"})
    assert response.status_code == 503
    assert response.json()["code"] == "adapter.not_connected"
    assert "1688" in response.json()["message"]


def test_add_offers_validates_each_item(api_client: TestClient) -> None:
    result = add_offers(
        api_client,
        [
            {"external_id": digits(), "title": "合法货", "source_type": "ali1688"},
            {"external_id": "12", "title": "坏编号", "source_type": "ali1688"},
            {"external_id": digits(), "title": "   ", "source_type": "ali1688"},
        ],
    )
    assert result["added"] == 1
    assert result["rejected"] == 2
    failed = [item for item in result["items"] if not item["ok"]]
    assert len(failed) == 2
    assert all(item["reasons"] for item in failed)
    assert _count_candidates() == 1


def test_batch_over_fifty_is_rejected_whole(api_client: TestClient) -> None:
    items = [
        {"external_id": digits(), "title": f"货{i}", "source_type": "ali1688"}
        for i in range(51)
    ]
    response = api_client.post("/api/v1/sourcing/offers", json={"items": items})
    assert response.status_code == 422
    assert response.json()["code"] == "rule.failed"
    assert "50" in response.json()["message"]
    assert _count_candidates() == 0


def test_same_batch_twice_is_idempotent(api_client: TestClient) -> None:
    item = {"external_id": digits(), "title": "幂等货", "source_type": "ali1688"}
    first = add_offers(api_client, [item])
    assert first["added"] == 1

    with psycopg.connect(load_settings().app_db_dsn) as conn:
        before = conn.execute(
            "SELECT id, updated_at FROM src_candidates WHERE external_id = %s",
            (item["external_id"],),
        ).fetchone()

    time.sleep(0.01)
    item["title"] = "幂等货-改名"
    second = add_offers(api_client, [item])
    assert second["updated"] == 1
    assert _count_candidates() == 1

    with psycopg.connect(load_settings().app_db_dsn) as conn:
        after = conn.execute(
            "SELECT id, title, updated_at FROM src_candidates WHERE external_id = %s",
            (item["external_id"],),
        ).fetchone()
    assert after[0] == before[0]
    assert after[1] == "幂等货-改名"
    assert after[2] > before[1]


def test_decision_whitelist_and_terminal_state(api_client: TestClient) -> None:
    candidate = create_candidate(api_client)
    bad = api_client.patch(
        f"/api/v1/sourcing/offers/{candidate['id']}", json={"decision": "unknown"}
    )
    assert bad.status_code == 400

    ok = api_client.patch(
        f"/api/v1/sourcing/offers/{candidate['id']}", json={"decision": "focus"}
    )
    assert ok.status_code == 200
    assert ok.json()["decision_label"] == "重点看"

    archive = api_client.post(
        f"/api/v1/sourcing/offers/{candidate['id']}/archive",
        json={"assets": [], "variants": []},
    )
    assert archive.status_code == 200

    back = api_client.patch(
        f"/api/v1/sourcing/offers/{candidate['id']}", json={"decision": "to_compare"}
    )
    assert back.status_code == 409

    again = api_client.post(
        f"/api/v1/sourcing/offers/{candidate['id']}/archive", json={}
    )
    assert again.status_code == 409


def test_detail_reports_missing_capabilities(api_client: TestClient) -> None:
    candidate = create_candidate(api_client)
    _use_adapter(
        api_client,
        FakeAdapter(error=AdapterError("not_connected", "1688 详情接口尚未接入")),
    )
    response = api_client.get(f"/api/v1/sourcing/offers/{candidate['id']}")
    assert response.status_code == 200
    assert response.json()["detail"] is None
    assert response.json()["detail_missing_capabilities"]
