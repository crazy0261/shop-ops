"""B9 平台仓储：调用记录、连接器、健康快照与版本位。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

import psycopg
from psycopg.rows import dict_row

from app.domains.platform.domain import rules


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


# --------------------------------------------------------------------------
# 调用记录
# --------------------------------------------------------------------------
def insert_call(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID | None,
    capability: str,
    model: str,
    vendor: str | None,
    is_primary: bool,
    switch_reason: str | None,
    request_digest: str,
    response_digest: str | None,
    status: str,
    latency_ms: int | None,
    cost_cents: int,
    request_summary: str | None,
    response_summary: str | None,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO plt_model_calls
                (store_id, capability, model, vendor, is_primary, switch_reason,
                 request_digest, response_digest, status, latency_ms, cost_cents,
                 request_summary, response_summary)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                store_id, capability, model, vendor, is_primary, switch_reason,
                request_digest, response_digest, status, latency_ms, cost_cents,
                request_summary, response_summary,
            ),
        )
        return cur.fetchone()["id"]


def update_call_status(conn: psycopg.Connection, call_id: uuid.UUID, status: str) -> None:
    conn.execute("UPDATE plt_model_calls SET status = %s WHERE id = %s", (status, call_id))


def list_calls(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID | None,
    capability: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> list[Mapping]:
    clauses = []
    params: list[object] = []
    if store_id is not None:
        clauses.append("store_id = %s")
        params.append(store_id)
    if capability:
        clauses.append("capability = %s")
        params.append(capability)
    if status:
        clauses.append("status = %s")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.extend([limit, offset])
    with _cursor(conn) as cur:
        cur.execute(
            f"SELECT * FROM plt_model_calls {where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
            params,
        )
        return cur.fetchall()


def count_calls(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID | None,
    capability: str | None,
    status: str | None,
) -> int:
    clauses = []
    params: list[object] = []
    if store_id is not None:
        clauses.append("store_id = %s")
        params.append(store_id)
    if capability:
        clauses.append("capability = %s")
        params.append(capability)
    if status:
        clauses.append("status = %s")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _cursor(conn) as cur:
        cur.execute(f"SELECT count(*) AS total FROM plt_model_calls {where}", params)
        return cur.fetchone()["total"]


def get_call(conn: psycopg.Connection, call_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM plt_model_calls WHERE id = %s", (call_id,))
        return cur.fetchone()


def recent_statuses(
    conn: psycopg.Connection, *, store_id: uuid.UUID | None, capability: str, limit: int = 10
) -> list[str]:
    with _cursor(conn) as cur:
        if store_id is None:
            cur.execute(
                "SELECT status FROM plt_model_calls WHERE capability = %s ORDER BY created_at DESC LIMIT %s",
                (capability, limit),
            )
        else:
            cur.execute(
                "SELECT status FROM plt_model_calls WHERE capability = %s AND store_id = %s ORDER BY created_at DESC LIMIT %s",
                (capability, store_id, limit),
            )
        return [row["status"] for row in cur.fetchall()]


# --------------------------------------------------------------------------
# 连接器
# --------------------------------------------------------------------------
def ensure_connectors(conn: psycopg.Connection) -> None:
    for kind in rules.CONNECTOR_KINDS:
        conn.execute(
            "INSERT INTO plt_connectors (kind) VALUES (%s) ON CONFLICT (kind) DO NOTHING",
            (kind,),
        )


def upsert_connector(
    conn: psycopg.Connection,
    *,
    kind: str,
    status: str,
    capabilities: list[str],
    last_ok: bool = False,
    last_error: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO plt_connectors (kind, status, capabilities, last_ok_at, last_error)
        VALUES (%s, %s, %s::jsonb, CASE WHEN %s THEN now() ELSE NULL END, %s)
        ON CONFLICT (kind) DO UPDATE SET
            status = EXCLUDED.status,
            capabilities = EXCLUDED.capabilities,
            last_ok_at = COALESCE(EXCLUDED.last_ok_at, plt_connectors.last_ok_at),
            last_error = EXCLUDED.last_error
        """,
        (kind, status, json.dumps(capabilities, ensure_ascii=False), last_ok, last_error),
    )


def list_connectors(conn: psycopg.Connection) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM plt_connectors ORDER BY kind")
        return cur.fetchall()


def get_connector(conn: psycopg.Connection, kind: str) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM plt_connectors WHERE kind = %s", (kind,))
        return cur.fetchone()


# --------------------------------------------------------------------------
# 健康快照（只追加）
# --------------------------------------------------------------------------
def insert_health(
    conn: psycopg.Connection, *, dimension: str, value: str, detail: str | None
) -> None:
    conn.execute(
        "INSERT INTO plt_health_snapshots (dimension, value, detail) VALUES (%s, %s, %s)",
        (dimension, value, detail),
    )


def latest_health(conn: psycopg.Connection) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (dimension) *
            FROM plt_health_snapshots
            ORDER BY dimension, captured_at DESC
            """
        )
        return cur.fetchall()


def recent_health(conn: psycopg.Connection, limit: int = 200) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM plt_health_snapshots ORDER BY captured_at DESC LIMIT %s", (limit,)
        )
        return cur.fetchall()


def last_capture(conn: psycopg.Connection):
    with _cursor(conn) as cur:
        cur.execute("SELECT max(captured_at) AS at FROM plt_health_snapshots")
        return cur.fetchone()["at"]


# --------------------------------------------------------------------------
# 版本位
# --------------------------------------------------------------------------
DEFAULT_VERSIONS = {
    "api": "1.0.0",
    "web": "1.0.0",
    "worker": "1.0.0",
    "scheduler": "1.0.0",
    "schema": "0016",
    "model": "mock",
    "content": "0.2",
}


def ensure_versions(conn: psycopg.Connection) -> None:
    for slot, version in DEFAULT_VERSIONS.items():
        conn.execute(
            "INSERT INTO plt_versions (slot, version) VALUES (%s, %s) ON CONFLICT (slot) DO NOTHING",
            (slot, version),
        )


def list_versions(conn: psycopg.Connection) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM plt_versions ORDER BY slot")
        return cur.fetchall()


def upsert_version(conn: psycopg.Connection, slot: str, version: str) -> None:
    conn.execute(
        """
        INSERT INTO plt_versions (slot, version) VALUES (%s, %s)
        ON CONFLICT (slot) DO UPDATE SET version = EXCLUDED.version, updated_at = now()
        """,
        (slot, version),
    )
