"""B6 票 06：旧配置迁移与掩码导出。"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.settings.application import service
from tests import b6_support as support

LEGACY = {
    "ali1688_app_key": "legacy-app-key-123",
    "ali1688_app_secret": "legacy-app-secret-456",
    "tts_app_key": "legacy-tts-key-789",
    "tts_app_secret": "legacy-tts-secret-000",
    "country": "US",
}


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def test_legacy_plugin_is_encrypted_and_masked(conn: psycopg.Connection) -> None:
    result = service.migrate_legacy(conn, legacy=LEGACY)
    assert "ali1688" in result["imported"]
    plugin = next(
        item for item in service.plugins(conn)["items"] if item["kind"] == "ali1688"
    )
    assert plugin["configured"] is True
    assert plugin["secrets"]["app_secret"] not in ("legacy-app-secret-456", "")
    assert "****" in plugin["secrets"]["app_secret"]
    row = conn.execute(
        "SELECT cipher_text FROM cfg_credentials WHERE holder_type = 'plugin' AND field_key = 'app_secret'"
    ).fetchone()
    assert row is not None
    assert "legacy-app-secret-456" not in row[0]


def test_orphan_store_credentials_go_to_default_store(conn: psycopg.Connection) -> None:
    result = service.migrate_legacy(conn, legacy=LEGACY)
    assert result["needs_review"] is True
    stores = {item["alias"]: item for item in service.stores(conn)["items"]}
    assert "迁移默认店" in stores
    default = stores["迁移默认店"]
    assert default["credentials"]["app_key"] != "legacy-tts-key-789"
    assert default["delete_blockers"] == []


def test_migration_is_idempotent(conn: psycopg.Connection) -> None:
    first = service.migrate_legacy(conn, legacy=LEGACY)
    second = service.migrate_legacy(conn, legacy=LEGACY)
    assert first["default_store_id"] == second["default_store_id"]
    count = conn.execute(
        "SELECT count(*) FROM cfg_stores WHERE alias = '迁移默认店'"
    ).fetchone()[0]
    assert count == 1


def test_plugin_export_has_masks_only(conn: psycopg.Connection) -> None:
    service.migrate_legacy(conn, legacy=LEGACY)
    data = service.export_settings(conn, kind="plugins")
    text = str(data["rows"])
    assert "legacy-app-secret-456" not in text
    assert "****" in text
    stores = service.export_settings(conn, kind="stores")
    store_text = str(stores["rows"])
    assert "legacy-tts-secret-000" not in store_text
    assert "****" in store_text
