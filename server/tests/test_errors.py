"""票 04：统一报错格式与追踪标识。"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.app import create_app
from app.api.errors import AppError


class _LoginBody(BaseModel):
    password: str


@pytest.fixture()
def app() -> FastAPI:
    application = create_app()

    @application.get("/_test/boom")
    def _boom() -> None:
        raise RuntimeError("secret internal detail abc123")

    @application.get("/_test/unauthorized")
    def _unauthorized() -> None:
        raise AppError(401, "auth.required", "请先登录")

    @application.get("/_test/store-required")
    def _store_required() -> None:
        raise AppError(400, "store.required", "缺少店铺")

    @application.get("/_test/state-conflict")
    def _state_conflict() -> None:
        raise AppError(409, "state.conflict", "当前状态不允许该操作")

    @application.post("/_test/login")
    def _login(body: _LoginBody) -> dict[str, str]:
        return {"ok": "yes"}

    return application


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


FIELDS = {"code", "message", "hint", "trace_id"}


def test_unknown_path_returns_structured_404(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == FIELDS
    assert body["code"] == "not_found"
    assert body["trace_id"]
    assert response.headers["X-Trace-Id"] == body["trace_id"]


def test_unhandled_exception_hides_details(client: TestClient) -> None:
    response = client.get("/_test/boom")
    assert response.status_code == 500
    body = response.json()
    assert set(body) == FIELDS
    assert body["code"] == "internal.error"
    assert body["trace_id"]
    raw = response.text
    assert "secret internal detail" not in raw
    assert "Traceback" not in raw


def test_unauthorized_maps_to_auth_required(client: TestClient) -> None:
    response = client.get("/_test/unauthorized")
    assert response.status_code == 401
    assert response.json()["code"] == "auth.required"


def test_missing_store_maps_to_store_required(client: TestClient) -> None:
    response = client.get("/_test/store-required")
    assert response.status_code == 400
    assert response.json()["code"] == "store.required"


def test_state_conflict_maps_to_state_conflict(client: TestClient) -> None:
    response = client.get("/_test/state-conflict")
    assert response.status_code == 409
    assert response.json()["code"] == "state.conflict"


def test_validation_error_does_not_echo_submitted_value(client: TestClient) -> None:
    response = client.post("/_test/login", json={"forgotten": "supersecret-value"})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "request.invalid"
    assert "password" in body["hint"]
    assert "supersecret-value" not in response.text


def test_trace_id_from_request_is_reused(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist", headers={"X-Trace-Id": "trace-123"})
    assert response.headers["X-Trace-Id"] == "trace-123"
    assert response.json()["trace_id"] == "trace-123"
