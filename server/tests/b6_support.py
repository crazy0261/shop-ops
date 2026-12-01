"""B6 测试共用：清店铺/账号/插件/凭据与审计。"""

from __future__ import annotations

import uuid

import psycopg


def clean(conn: psycopg.Connection) -> None:
    targets = "SELECT id FROM cfg_stores WHERE alias LIKE 'B6%' OR alias = '迁移默认店'"
    for table in (
        "lst_listings",
        "pub_plans",
        "fin_cost_cards",
        "fin_settlements",
        "fin_entries",
        "ins_metrics",
        "ins_reports",
        "cnt_productions",
    ):
        conn.execute(f"DELETE FROM {table} WHERE store_id IN ({targets})")
    conn.execute(
        """
        DELETE FROM cfg_credentials
        WHERE holder_id IN (
            SELECT id FROM cfg_stores
            WHERE alias LIKE 'B6%' OR alias = '迁移默认店'
        )
        """
    )
    conn.execute("DELETE FROM cfg_credentials WHERE holder_type = 'plugin'")
    conn.execute("DELETE FROM cfg_stores WHERE alias LIKE 'B6%' OR alias = '迁移默认店'")
    conn.execute(
        """
        UPDATE cfg_plugins
        SET config = '{}'::jsonb, last_test_at = NULL, last_test_result = NULL
        """
    )
    conn.execute("TRUNCATE core_audits")
    conn.commit()


def alias() -> str:
    return "B6" + uuid.uuid4().hex[:6].upper()


def store_body(alias_value: str | None = None, **overrides) -> dict:
    body = {
        "name": "测试店铺",
        "alias": alias_value or alias(),
        "country": "US",
        "authorization_url": "https://example.com/auth?state=demo",
        "app_key": "key-1234567890",
        "app_secret": "secret-0987654321",
    }
    body.update(overrides)
    return body
