"""B6 票 02：店铺/账号/插件/凭据接口。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import load_settings
from tests import b6_support as support


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(create_app(), raise_server_exceptions=False) as test_client:
        yield test_client


def _create(client: TestClient, **overrides) -> dict:
    response = client.post("/api/v1/settings/stores", json=support.store_body(**overrides))
    assert response.status_code == 200, response.text
    return response.json()


def test_create_store_masks_credentials(client: TestClient) -> None:
    created = _create(client)
    assert created["credentials"]["app_key"] != "key-1234567890"
    assert created["credentials"]["app_secret"] != "secret-0987654321"
    assert "****" in created["credentials"]["app_key"]
    assert created["can_delete"] is True
    listing = client.get("/api/v1/settings/stores")
    assert listing.status_code == 200
    found = next(item for item in listing.json()["items"] if item["id"] == created["id"])
    assert found["credentials"]["app_secret"] != "secret-0987654321"


def test_alias_validation(client: TestClient) -> None:
    _create(client)
    duplicate = client.post("/api/v1/settings/stores", json=support.store_body(alias="B6DUP01"))
    assert duplicate.status_code == 200
    again = client.post("/api/v1/settings/stores", json=support.store_body(alias="b6dup01"))
    assert again.status_code == 409

    too_long = client.post(
        "/api/v1/settings/stores", json=support.store_body(alias="B6" + "X" * 11)
    )
    assert too_long.status_code == 400
    missing_country = client.post(
        "/api/v1/settings/stores", json=support.store_body(country="")
    )
    assert missing_country.status_code == 400


def test_update_empty_secret_does_not_overwrite(client: TestClient) -> None:
    created = _create(client)
    before = created["credentials"]["app_secret"]
    updated = client.patch(
        f"/api/v1/settings/stores/{created['id']}",
        json={"name": "改名", "app_key": "", "app_secret": ""},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "改名"
    assert updated.json()["credentials"]["app_secret"] == before

    rotated = client.patch(
        f"/api/v1/settings/stores/{created['id']}",
        json={"app_secret": "new-secret-abcdefghij"},
    )
    assert rotated.status_code == 200
    assert rotated.json()["credentials"]["app_secret"] != before
    assert "new-secret" not in rotated.text


def test_authorize_url_has_state(client: TestClient) -> None:
    created = _create(client)
    response = client.get(
        "/api/v1/settings/authorize-url", params={"store_id": created["id"]}
    )
    assert response.status_code == 200
    assert "state=" in response.json()["url"]


def test_test_store_cannot_be_deleted(client: TestClient) -> None:
    created = _create(client, is_test=True)
    response = client.delete(f"/api/v1/settings/stores/{created['id']}")
    assert response.status_code == 409


def test_store_with_listing_cannot_be_deleted(
    client: TestClient, conn: psycopg.Connection
) -> None:
    created = _create(client)
    product = conn.execute(
        "INSERT INTO prd_products (title) VALUES ('删除检查商品') RETURNING id"
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO lst_listings (store_id, product_id, title, status, version)
        VALUES (%s, %s, 'Listing', 'draft', 1)
        """,
        (created["id"], product),
    )
    conn.commit()
    response = client.delete(f"/api/v1/settings/stores/{created['id']}")
    assert response.status_code == 409
    assert "Listing" in response.json()["message"]


def test_empty_store_can_be_deleted(client: TestClient) -> None:
    created = _create(client)
    response = client.delete(f"/api/v1/settings/stores/{created['id']}")
    assert response.status_code == 200
    assert response.json()["deleted"] is True


def test_accounts_rules(client: TestClient) -> None:
    store = _create(client)
    bad = client.post(
        f"/api/v1/settings/stores/{store['id']}/accounts",
        json={"platform_handle": "no-at-sign"},
    )
    assert bad.status_code == 400
    first = client.post(
        f"/api/v1/settings/stores/{store['id']}/accounts",
        json={
            "platform_handle": "@b6_creator",
            "auth_status": "authorized",
            "access_token": "creator-token-123456",
        },
    )
    assert first.status_code == 200, first.text
    assert first.json()["credentials"]["access_token"] != "creator-token-123456"
    duplicate = client.post(
        f"/api/v1/settings/stores/{store['id']}/accounts",
        json={"platform_handle": "@B6_CREATOR"},
    )
    assert duplicate.status_code == 409
    listing = client.get(f"/api/v1/settings/stores/{store['id']}/accounts")
    assert listing.status_code == 200
    assert listing.json()["items"][0]["auth_label"] == "已授权"


def test_plugins_fixed_three_and_whitelist(client: TestClient) -> None:
    listing = client.get("/api/v1/settings/plugins")
    assert listing.status_code == 200
    assert {item["kind"] for item in listing.json()["items"]} == {
        "ali1688", "daren", "designkit"
    }
    unknown = client.put(
        "/api/v1/settings/plugins/ali1688",
        json={"fields": {"random_field": "x"}},
    )
    assert unknown.status_code == 400

    saved = client.put(
        "/api/v1/settings/plugins/ali1688",
        json={"fields": {"app_key": "ak-123456789", "app_secret": "as-123456789"}},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["configured"] is True
    assert saved.json()["secrets"]["app_secret"] != "as-123456789"

    tested = client.post("/api/v1/settings/plugins/ali1688/test")
    assert tested.status_code == 200
    assert "平台错误原文" in tested.json()["message"]


def test_rotate_credential_returns_mask_only(
    client: TestClient, conn: psycopg.Connection
) -> None:
    created = _create(client)
    credential_id = conn.execute(
        """
        SELECT id FROM cfg_credentials
        WHERE holder_type = 'store' AND holder_id = %s AND field_key = 'app_secret'
        """,
        (created["id"],),
    ).fetchone()[0]
    response = client.post(
        f"/api/v1/settings/credentials/{credential_id}/rotate",
        json={"value": "rotated-secret-abcdef"},
    )
    assert response.status_code == 200
    assert response.json()["key_version"] == 2
    assert "rotated-secret" not in response.text


def test_export_contains_masks_only(client: TestClient, conn: psycopg.Connection) -> None:
    created = _create(client)
    exported = client.get("/api/v1/settings/export", params={"kind": "stores"})
    assert exported.status_code == 200
    assert "secret-0987654321" not in exported.text
    assert "****" in exported.text
    # AC-15：读取凭据留审计（无值）。
    audits = conn.execute(
        "SELECT count(*) FROM core_audits WHERE action = 'credential.read'"
    ).fetchone()[0]
    assert audits >= 1
    assert created["id"]
