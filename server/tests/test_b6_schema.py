"""B6 票 01：四张 cfg_ 表、既有 cfg_stores 约束与加密端口。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from cryptography.fernet import Fernet

from app.config import load_settings
from app.core import crypto

APPENDIX_A_COLUMNS = {
    "cfg_stores": {
        "id", "name", "alias", "country", "authorization_url", "status",
        "is_test", "created_at", "updated_at",
    },
    "cfg_accounts": {
        "id", "store_id", "platform_handle", "display_name", "auth_status",
        "quota_text", "created_at",
    },
    "cfg_plugins": {
        "id", "kind", "config", "last_test_at", "last_test_result",
    },
    "cfg_credentials": {
        "id", "holder_type", "holder_id", "field_key", "cipher_text",
        "masked", "key_version", "updated_at",
    },
}

AUTH_STATUSES = ("authorized", "expired", "not_authorized")
PLUGIN_KINDS = ("ali1688", "daren", "designkit")

EXPECTED_INDEXES = {
    "ux_cfg_accounts_store_handle",
    "ix_cfg_accounts_store_auth",
    "ux_cfg_plugins_kind",
    "ux_cfg_credentials_holder_field",
}


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _store(conn: psycopg.Connection, alias: str | None = None, country: str = "US") -> uuid.UUID:
    alias = alias or ("S" + uuid.uuid4().hex[:6])
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('配置店', %s, %s) RETURNING id",
        (alias, country),
    ).fetchone()[0]


def _account(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    handle: str = "@aurora_home",
    auth_status: str = "authorized",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO cfg_accounts (store_id, platform_handle, display_name, auth_status)
        VALUES (%s, %s, 'Aurora', %s)
        RETURNING id
        """,
        (store_id, handle, auth_status),
    ).fetchone()[0]


def _credential(
    conn: psycopg.Connection,
    holder_type: str = "store",
    holder_id: uuid.UUID | None = None,
    field_key: str = "app_key",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO cfg_credentials
            (holder_type, holder_id, field_key, cipher_text, masked)
        VALUES (%s, %s, %s, 'cipher-text', '****')
        RETURNING id
        """,
        (holder_type, holder_id or uuid.uuid4(), field_key),
    ).fetchone()[0]


def test_four_tables_and_columns(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        """
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = ANY(%s)
        """,
        (list(APPENDIX_A_COLUMNS),),
    ).fetchall()
    actual: dict[str, set[str]] = {table: set() for table in APPENDIX_A_COLUMNS}
    for table, column in rows:
        actual[table].add(column)
    assert actual == APPENDIX_A_COLUMNS


def test_store_constraints_are_preserved(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _store(conn, alias="0123456789abc")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        _store(conn, country="   ")
    conn.rollback()
    _store(conn, alias="SameAlias")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _store(conn, alias="samealias")


def test_test_store_flag_cannot_be_cleared(conn: psycopg.Connection) -> None:
    store_id = conn.execute(
        "INSERT INTO cfg_stores (name, alias, country, is_test) VALUES ('测试店', %s, 'US', true) RETURNING id",
        ("T" + uuid.uuid4().hex[:6],),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE cfg_stores SET is_test = false WHERE id = %s", (store_id,))


def test_account_handle_and_uniqueness(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _account(conn, store_id, handle="aurora_home")
    conn.rollback()
    store_id = _store(conn)
    _account(conn, store_id, handle="@aurora_home")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _account(conn, store_id, handle="@aurora_home")
    conn.rollback()
    first = _store(conn)
    second = _store(conn)
    _account(conn, first, handle="@same")
    _account(conn, second, handle="@same")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _account(conn, first, handle="@Same")


def test_account_auth_status_is_three_valued(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _account(conn, store_id, auth_status="unknown")
    conn.rollback()
    store_id = _store(conn)
    for index, status in enumerate(AUTH_STATUSES):
        _account(conn, store_id, handle=f"@h{index}", auth_status=status)


def test_plugins_are_three_and_not_deletable(conn: psycopg.Connection) -> None:
    # 三条插件是全局固定行；服务启动时已确保存在，这里幂等补种。
    for kind in PLUGIN_KINDS:
        conn.execute(
            "INSERT INTO cfg_plugins (kind) VALUES (%s) ON CONFLICT (kind) DO NOTHING",
            (kind,),
        )
    conn.commit()
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("INSERT INTO cfg_plugins (kind) VALUES ('ali1688')")
    conn.rollback()
    plugin_id = conn.execute("SELECT id FROM cfg_plugins LIMIT 1").fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM cfg_plugins WHERE id = %s", (plugin_id,))


def test_plugin_kind_whitelist(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO cfg_plugins (kind) VALUES ('fourth')")


def test_credentials_store_no_plaintext_and_allow_multiple_fields(
    conn: psycopg.Connection,
) -> None:
    columns = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'cfg_credentials'"
        ).fetchall()
    }
    assert "plain_text" not in columns
    holder_id = uuid.uuid4()
    _credential(conn, holder_type="plugin", holder_id=holder_id, field_key="app_secret")
    _credential(conn, holder_id=holder_id, field_key="app_key")
    _credential(conn, holder_id=holder_id, field_key="app_secret")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _credential(conn, holder_id=holder_id, field_key="app_key")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO cfg_credentials (holder_type, holder_id, field_key, cipher_text, masked)
            VALUES ('store', %s, 'x', '', '****')
            """,
            (uuid.uuid4(),),
        )


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names


def test_crypto_envelope_roundtrip_and_mask(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(crypto.MASTER_KEY_ENV, Fernet.generate_key().decode())
    cipher_text, masked = crypto.encrypt("sk-live-1234567890")
    assert cipher_text != "sk-live-1234567890"
    assert "1234567890" not in masked
    assert "wrapped_key" in cipher_text
    assert crypto.decrypt(cipher_text) == "sk-live-1234567890"


def test_short_secret_is_fully_masked() -> None:
    assert crypto.mask("Abc123!Xy") == "****"
    assert crypto.mask("short") == "****"


def test_master_key_missing_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(crypto, "_raw_master_key", lambda: None)
    with pytest.raises(crypto.CryptoUnavailable):
        crypto.require_ready()
    with pytest.raises(crypto.CryptoUnavailable):
        crypto.encrypt("x")
