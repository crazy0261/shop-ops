"""会话与店铺查询：直接走 psycopg，表结构见 B0 基线迁移。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

STORE_COLUMNS = "s.id, s.name, s.alias, s.country, s.status, s.is_test"

SESSION_SQL = f"""
SELECT cs.id AS session_id, cs.expires_at, {STORE_COLUMNS}
FROM core_sessions cs
LEFT JOIN cfg_stores s ON s.id = cs.store_id
WHERE cs.token_digest = %s
"""


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row)


def first_enabled_store(conn: psycopg.Connection) -> Mapping | None:
    return conn.execute(
        f"""
        SELECT {STORE_COLUMNS}
        FROM cfg_stores s
        WHERE s.status = 'enabled'
        ORDER BY s.created_at, s.id
        LIMIT 1
        """
    ).fetchone()


def find_enabled_store(conn: psycopg.Connection, store_id: UUID) -> Mapping | None:
    return conn.execute(
        f"SELECT {STORE_COLUMNS} FROM cfg_stores s WHERE s.id = %s AND s.status = 'enabled'",
        (store_id,),
    ).fetchone()


def find_any_store(conn: psycopg.Connection, store_id: UUID) -> Mapping | None:
    return conn.execute(
        f"SELECT {STORE_COLUMNS} FROM cfg_stores s WHERE s.id = %s",
        (store_id,),
    ).fetchone()


def create_session(
    conn: psycopg.Connection,
    *,
    digest: str,
    expires_at: datetime,
    store_id: UUID | None,
) -> None:
    conn.execute(
        """
        INSERT INTO core_sessions (token_digest, expires_at, store_id)
        VALUES (%s, %s, %s)
        """,
        (digest, expires_at, store_id),
    )


def find_session(conn: psycopg.Connection, digest: str) -> Mapping | None:
    return conn.execute(SESSION_SQL, (digest,)).fetchone()


def touch_session(conn: psycopg.Connection, session_id: UUID, now: datetime) -> None:
    conn.execute(
        "UPDATE core_sessions SET last_seen_at = %s WHERE id = %s",
        (now, session_id),
    )


def delete_session(conn: psycopg.Connection, digest: str) -> None:
    conn.execute("DELETE FROM core_sessions WHERE token_digest = %s", (digest,))


def set_current_store(conn: psycopg.Connection, session_id: UUID, store_id: UUID) -> None:
    conn.execute(
        "UPDATE core_sessions SET store_id = %s WHERE id = %s",
        (store_id, session_id),
    )


def store_payload(store: Mapping | None) -> dict | None:
    if store is None or store.get("id") is None:
        return None
    return {
        "id": str(store["id"]),
        "name": store["name"],
        "alias": store["alias"],
        "country": store["country"],
        "status": store["status"],
        "is_test": store["is_test"],
    }
