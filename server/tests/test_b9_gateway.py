"""B9 票 02：模型网关主备切换与 MOCK。"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.platform.application import service
from app.domains.platform.domain import rules


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    connection.execute("TRUNCATE plt_model_calls CASCADE")
    connection.commit()
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _calls(conn):
    return service.list_calls(conn, page_size=50)["items"]


def test_mock_when_no_key(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    monkeypatch.delenv("SHOPOPS_MODEL_KEY", raising=False)
    result = service.call_model(conn, capability="文本文案", prompt="写一段文案")
    assert result["status"] == "mock"
    assert result["model"] == "mock"
    assert result["cost_cents"] == 0
    assert result["simulated"] is True
    call = _calls(conn)[0]
    assert call["status"] == "mock"
    assert call["cost_cents"] == 0
    assert call["mock"] is True


def _with_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHOPOPS_MODEL_KEY", "test-key")
    monkeypatch.setenv("SHOPOPS_MODEL_PRIMARY", "primary-model")
    monkeypatch.setenv("SHOPOPS_MODEL_FALLBACK", "fallback-model")


def test_timeout_switches_to_fallback(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_key(monkeypatch)

    def transport(model: str, prompt: str) -> str:
        if model == "primary-model":
            raise TimeoutError("timeout")
        return "fallback output"

    result = service.call_model(conn, capability="文本文案", prompt="p", transport=transport)
    assert result["status"] == "success"
    assert result["switched"] is True
    assert result["switch_reason"] == "timeout"
    call = _calls(conn)[0]
    assert call["is_primary"] is False
    assert "timeout" in call["switch_reason"]


def test_rate_limit_and_error_switch(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_key(monkeypatch)
    for exc_type, reason in ((rules.ModelRateLimited, "rate_limit"), (ConnectionError, "error")):
        def transport(model: str, prompt: str, exc_type=exc_type) -> str:
            if model == "primary-model":
                raise exc_type("boom")
            return "fallback"

        result = service.call_model(conn, capability="文本文案", prompt="p", transport=transport)
        assert result["switch_reason"] == reason


def test_business_failure_does_not_switch(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_key(monkeypatch)
    called = {"backup": False}

    def transport(model: str, prompt: str) -> str:
        if model == "primary-model":
            raise ValueError("业务性失败")
        called["backup"] = True
        return "backup"

    result = service.call_model(conn, capability="文本文案", prompt="p", transport=transport)
    assert result["status"] == "failed"
    assert result["switched"] is False
    assert called["backup"] is False


def test_both_fail_keeps_both_reasons(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_key(monkeypatch)

    def transport(model: str, prompt: str) -> str:
        raise TimeoutError(model)

    result = service.call_model(conn, capability="文本文案", prompt="p", transport=transport)
    assert result["status"] == "failed"
    call = _calls(conn)[0]
    assert "primary-model" in call["switch_reason"] or "主用" in call["switch_reason"]
    assert "备用失败" in call["switch_reason"]


def test_three_consecutive_failures_mark_manual(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_key(monkeypatch)

    def transport(model: str, prompt: str) -> str:
        raise TimeoutError("timeout")

    services = [
        service.call_model(conn, capability="文本文案", prompt="p", transport=transport)
        for _ in range(3)
    ]
    assert services[-1]["status"] == "manual"
    assert services[-1]["consecutive_failures"] >= 3
