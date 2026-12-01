"""B6 配置仓储：店铺、发布账号、插件与凭据。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

import psycopg
from psycopg.rows import dict_row

from app.domains.settings.domain import rules


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


def list_stores(conn: psycopg.Connection) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_stores ORDER BY created_at, id")
        return cur.fetchall()


def get_store(conn: psycopg.Connection, store_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_stores WHERE id = %s", (store_id,))
        return cur.fetchone()


def insert_store(
    conn: psycopg.Connection,
    *,
    name: str,
    alias: str,
    country: str,
    authorization_url: str | None,
    is_test: bool = False,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cfg_stores (name, alias, country, authorization_url, status, is_test)
            VALUES (%s, %s, %s, %s, 'enabled', %s)
            RETURNING id
            """,
            (name, alias, country, authorization_url, is_test),
        )
        return cur.fetchone()["id"]


def update_store(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    *,
    name: str,
    alias: str,
    country: str,
    authorization_url: str | None,
) -> None:
    conn.execute(
        """
        UPDATE cfg_stores
        SET name = %s, alias = %s, country = %s, authorization_url = %s, updated_at = now()
        WHERE id = %s
        """,
        (name, alias, country, authorization_url, store_id),
    )


def set_store_status(conn: psycopg.Connection, store_id: uuid.UUID, status: str) -> None:
    conn.execute(
        "UPDATE cfg_stores SET status = %s, updated_at = now() WHERE id = %s",
        (status, store_id),
    )


def delete_store(conn: psycopg.Connection, store_id: uuid.UUID) -> None:
    conn.execute("DELETE FROM cfg_credentials WHERE holder_type = 'store' AND holder_id = %s", (store_id,))
    conn.execute("DELETE FROM cfg_stores WHERE id = %s", (store_id,))


def store_blockers(conn: psycopg.Connection, store_id: uuid.UUID) -> dict[str, bool]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT
                EXISTS (SELECT 1 FROM lst_listings WHERE store_id = %s) AS listing,
                EXISTS (SELECT 1 FROM pub_plans WHERE store_id = %s) AS plans,
                EXISTS (
                    SELECT 1 FROM fin_cost_cards WHERE store_id = %s
                    UNION ALL SELECT 1 FROM fin_settlements WHERE store_id = %s
                    UNION ALL SELECT 1 FROM fin_entries WHERE store_id = %s
                ) AS finance,
                EXISTS (
                    SELECT 1 FROM ins_metrics WHERE store_id = %s
                    UNION ALL SELECT 1 FROM ins_reports WHERE store_id = %s
                ) AS metrics
            """,
            (store_id, store_id, store_id, store_id, store_id, store_id, store_id),
        )
        return dict(cur.fetchone())


def count_accounts(conn: psycopg.Connection, store_id: uuid.UUID) -> int:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT count(*) AS total FROM cfg_accounts WHERE store_id = %s", (store_id,)
        )
        return cur.fetchone()["total"]


# --------------------------------------------------------------------------
# 发布账号
# --------------------------------------------------------------------------
def list_accounts(conn: psycopg.Connection, store_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM cfg_accounts WHERE store_id = %s ORDER BY created_at, platform_handle",
            (store_id,),
        )
        return cur.fetchall()


def get_account(conn: psycopg.Connection, account_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_accounts WHERE id = %s", (account_id,))
        return cur.fetchone()


def insert_account(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    platform_handle: str,
    display_name: str | None,
    auth_status: str,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cfg_accounts (store_id, platform_handle, display_name, auth_status)
            VALUES (%s, %s, %s, %s)
            RETURNING id
            """,
            (store_id, platform_handle, display_name, auth_status),
        )
        return cur.fetchone()["id"]


def update_account(
    conn: psycopg.Connection,
    account_id: uuid.UUID,
    *,
    display_name: str | None,
    auth_status: str,
) -> None:
    conn.execute(
        "UPDATE cfg_accounts SET display_name = %s, auth_status = %s WHERE id = %s",
        (display_name, auth_status, account_id),
    )


# --------------------------------------------------------------------------
# 插件
# --------------------------------------------------------------------------
def ensure_plugins(conn: psycopg.Connection) -> None:
    for kind in rules.PLUGIN_KINDS:
        conn.execute(
            "INSERT INTO cfg_plugins (kind) VALUES (%s) ON CONFLICT (kind) DO NOTHING",
            (kind,),
        )


def list_plugins(conn: psycopg.Connection) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_plugins ORDER BY kind")
        return cur.fetchall()


def get_plugin(conn: psycopg.Connection, kind: str) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_plugins WHERE kind = %s", (kind,))
        return cur.fetchone()


def update_plugin(
    conn: psycopg.Connection,
    *,
    kind: str,
    config: Mapping,
    last_test_result: str | None = None,
) -> None:
    if last_test_result is None:
        conn.execute(
            "UPDATE cfg_plugins SET config = %s::jsonb WHERE kind = %s",
            (json.dumps(dict(config), ensure_ascii=False), kind),
        )
    else:
        conn.execute(
            """
            UPDATE cfg_plugins
            SET config = %s::jsonb, last_test_at = now(), last_test_result = %s
            WHERE kind = %s
            """,
            (json.dumps(dict(config), ensure_ascii=False), last_test_result, kind),
        )


# --------------------------------------------------------------------------
# 凭据
# --------------------------------------------------------------------------
def list_credentials(
    conn: psycopg.Connection, holder_type: str, holder_id: uuid.UUID
) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM cfg_credentials
            WHERE holder_type = %s AND holder_id = %s
            ORDER BY field_key
            """,
            (holder_type, holder_id),
        )
        return cur.fetchall()


def get_credential(conn: psycopg.Connection, credential_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_credentials WHERE id = %s", (credential_id,))
        return cur.fetchone()


def upsert_credential(
    conn: psycopg.Connection,
    *,
    holder_type: str,
    holder_id: uuid.UUID,
    field_key: str,
    cipher_text: str,
    masked: str,
) -> None:
    conn.execute(
        """
        INSERT INTO cfg_credentials
            (holder_type, holder_id, field_key, cipher_text, masked)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (holder_type, holder_id, field_key) DO UPDATE SET
            cipher_text = EXCLUDED.cipher_text,
            masked = EXCLUDED.masked,
            key_version = cfg_credentials.key_version + 1,
            updated_at = now()
        """,
        (holder_type, holder_id, field_key, cipher_text, masked),
    )
