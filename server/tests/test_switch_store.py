"""票 06：切换当前店铺。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import Settings, load_settings

SESSION_PATH = "/api/v1/core/session"
SWITCH_PATH = "/api/v1/core/session/current-store"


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
    alias: str,
    *,
    status: str = "enabled",
    created_at: datetime | None = None,
) -> uuid.UUID:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        row = conn.execute(
            """
            INSERT INTO cfg_stores (name, alias, country, status, created_at, updated_at)
            VALUES ('测试店', %s, 'US', %s, COALESCE(%s, now()), now())
            RETURNING id
            """,
            (alias, status, created_at),
        ).fetchone()
    assert row is not None
    return row[0]


def _login(client: TestClient, settings: Settings) -> None:
    response = client.post(SESSION_PATH, json={"password": settings.app_password})
    assert response.status_code == 200, response.text


def _setup_two_stores(env: tuple[TestClient, Settings]) -> tuple[TestClient, uuid.UUID]:
    client, settings = env
    now = datetime.now(timezone.utc)
    _make_store("Tdefault", created_at=now - timedelta(hours=2))
    target = _make_store("Ttarget", created_at=now - timedelta(hours=1))
    _login(client, settings)
    assert client.get(SESSION_PATH).json()["store"]["alias"] == "Tdefault"
    return client, target


def test_switch_to_enabled_store(env: tuple[TestClient, Settings]) -> None:
    client, target = _setup_two_stores(env)

    response = client.put(SWITCH_PATH, json={"store_id": str(target)})
    assert response.status_code == 200
    assert response.json()["store"]["alias"] == "Ttarget"
    assert client.get(SESSION_PATH).json()["store"]["alias"] == "Ttarget"


def test_switch_is_idempotent(env: tuple[TestClient, Settings]) -> None:
    client, target = _setup_two_stores(env)

    first = client.put(SWITCH_PATH, json={"store_id": str(target)})
    second = client.put(SWITCH_PATH, json={"store_id": str(target)})
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


def test_disabled_store_is_rejected_and_keeps_current(env: tuple[TestClient, Settings]) -> None:
    client, _ = _setup_two_stores(env)
    disabled = _make_store("Tdisabled", status="disabled")

    response = client.put(SWITCH_PATH, json={"store_id": str(disabled)})
    assert response.status_code == 409
    assert response.json()["code"] == "store.disabled"
    assert client.get(SESSION_PATH).json()["store"]["alias"] == "Tdefault"


def test_unknown_store_is_not_found_and_keeps_current(env: tuple[TestClient, Settings]) -> None:
    client, _ = _setup_two_stores(env)

    response = client.put(SWITCH_PATH, json={"store_id": str(uuid.uuid4())})
    assert response.status_code == 404
    assert response.json()["code"] == "store.not_found"
    assert client.get(SESSION_PATH).json()["store"]["alias"] == "Tdefault"


def test_missing_store_id_is_bad_request(env: tuple[TestClient, Settings]) -> None:
    client, _ = _setup_two_stores(env)

    response = client.put(SWITCH_PATH, json={})
    assert response.status_code == 400
    assert response.json()["code"] == "store.required"
    assert client.get(SESSION_PATH).json()["store"]["alias"] == "Tdefault"


def test_switch_requires_login(env: tuple[TestClient, Settings]) -> None:
    client, _ = env
    store = _make_store("Tanonymous")

    response = client.put(SWITCH_PATH, json={"store_id": str(store)})
    assert response.status_code == 401
    assert response.json()["code"] == "auth.required"
