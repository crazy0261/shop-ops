"""票 05：登录、查会话与退出。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import Settings, load_settings
from app.core import session as session_logic

SESSION_PATH = "/api/v1/core/session"


def _clean() -> None:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        conn.execute("DELETE FROM core_sessions")
        conn.execute("DELETE FROM cfg_stores WHERE alias LIKE 'T%'")


@pytest.fixture()
def env() -> Iterator[tuple[TestClient, Settings]]:
    _clean()
    settings = load_settings()
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        yield client, settings
    _clean()


def _make_store(
    *,
    status: str = "enabled",
    created_at: datetime | None = None,
    alias: str | None = None,
) -> uuid.UUID:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        row = conn.execute(
            """
            INSERT INTO cfg_stores (name, alias, country, status, created_at, updated_at)
            VALUES ('测试店', %s, 'US', %s, COALESCE(%s, now()), now())
            RETURNING id
            """,
            (alias or ("T" + uuid.uuid4().hex[:7]), status, created_at),
        ).fetchone()
    assert row is not None
    return row[0]


def _login(client: TestClient, settings: Settings) -> None:
    response = client.post(SESSION_PATH, json={"password": settings.app_password})
    assert response.status_code == 200, response.text


def test_login_sets_httponly_cookie_and_returns_store(env: tuple[TestClient, Settings]) -> None:
    client, settings = env
    _make_store(alias="Tmain1")

    response = client.post(SESSION_PATH, json={"password": settings.app_password})
    assert response.status_code == 200
    body = response.json()
    assert body["store"]["alias"] == "Tmain1"
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie

    current = client.get(SESSION_PATH)
    assert current.status_code == 200
    assert current.json()["store"]["alias"] == "Tmain1"


def test_wrong_password_returns_auth_failed_without_echo(env: tuple[TestClient, Settings]) -> None:
    client, _ = env
    submitted = "definitely-not-the-password"
    response = client.post(SESSION_PATH, json={"password": submitted})
    assert response.status_code == 401
    assert response.json()["code"] == "auth.failed"
    assert submitted not in response.text


def test_missing_password_returns_422(env: tuple[TestClient, Settings]) -> None:
    client, _ = env
    response = client.post(SESSION_PATH, json={})
    assert response.status_code == 422
    assert response.json()["code"] == "request.invalid"


def test_get_session_without_cookie_requires_login(env: tuple[TestClient, Settings]) -> None:
    client, _ = env
    response = client.get(SESSION_PATH)
    assert response.status_code == 401
    assert response.json()["code"] == "auth.required"


def test_expired_session_returns_auth_expired(env: tuple[TestClient, Settings]) -> None:
    client, _ = env
    token = "expired-token-for-test"
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        conn.execute(
            "INSERT INTO core_sessions (token_digest, expires_at) VALUES (%s, now() - interval '1 hour')",
            (session_logic.token_digest(token),),
        )
    client.cookies.set(session_logic.COOKIE_NAME, token)
    response = client.get(SESSION_PATH)
    assert response.status_code == 401
    assert response.json()["code"] == "auth.expired"


def test_logout_invalidates_session_and_is_repeatable(env: tuple[TestClient, Settings]) -> None:
    client, settings = env
    _login(client, settings)
    assert client.get(SESSION_PATH).status_code == 200

    first = client.delete(SESSION_PATH)
    assert first.status_code == 204
    assert client.get(SESSION_PATH).status_code == 401

    again = client.delete(SESSION_PATH)
    assert again.status_code == 204


def test_login_without_enabled_store_returns_null_store(env: tuple[TestClient, Settings]) -> None:
    client, settings = env
    _login(client, settings)
    current = client.get(SESSION_PATH)
    assert current.status_code == 200
    assert current.json()["store"] is None


def test_default_store_is_first_enabled(env: tuple[TestClient, Settings]) -> None:
    client, settings = env
    now = datetime.now(timezone.utc)
    _make_store(alias="Tlater", created_at=now - timedelta(hours=1))
    _make_store(alias="Tearly", created_at=now - timedelta(hours=2))
    _make_store(alias="Toff", created_at=now - timedelta(hours=3), status="disabled")

    _login(client, settings)
    current = client.get(SESSION_PATH)
    assert current.json()["store"]["alias"] == "Tearly"
