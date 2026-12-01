"""B2B 上架仓储：dict_row 游标，按店隔离。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

import psycopg
from psycopg.rows import dict_row


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


def get_store(conn: psycopg.Connection, store_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_stores WHERE id = %s", (store_id,))
        return cur.fetchone()


def get_product(conn: psycopg.Connection, product_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM prd_products WHERE id = %s", (product_id,))
        return cur.fetchone()


def latest_evidence(conn: psycopg.Connection, product_id: uuid.UUID) -> dict[str, Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (field_key) *
            FROM prd_field_evidence
            WHERE product_id = %s
            ORDER BY field_key, collected_at DESC
            """,
            (product_id,),
        )
        return {row["field_key"]: row for row in cur.fetchall()}


def get_category(conn: psycopg.Connection, category_id: uuid.UUID | None) -> Mapping | None:
    if category_id is None:
        return None
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM src_categories WHERE id = %s", (category_id,))
        return cur.fetchone()


def list_variants(conn: psycopg.Connection, product_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM prd_variants WHERE product_id = %s ORDER BY variant_name",
            (product_id,),
        )
        return cur.fetchall()


def list_assets(conn: psycopg.Connection, product_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM prd_assets WHERE product_id = %s ORDER BY sort_no",
            (product_id,),
        )
        return cur.fetchall()


def market_price(conn: psycopg.Connection, product_id: uuid.UUID):
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT market_price FROM prc_market_inputs WHERE product_id = %s",
            (product_id,),
        )
        row = cur.fetchone()
        return row["market_price"] if row else None


def get_listing(conn: psycopg.Connection, listing_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM lst_listings WHERE id = %s", (listing_id,))
        return cur.fetchone()


def get_by_store_product(
    conn: psycopg.Connection, store_id: uuid.UUID, product_id: uuid.UUID
) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM lst_listings WHERE store_id = %s AND product_id = %s",
            (store_id, product_id),
        )
        return cur.fetchone()


def insert_listing(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    title: str,
    status: str,
    version: int,
    category_leaf: str | None,
    price,
    currency: str | None,
    language: str | None,
    payload: Mapping,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO lst_listings
                (store_id, product_id, title, status, version, category_leaf,
                 price, currency, language, source_snapshot)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (
                store_id, product_id, title, status, version, category_leaf,
                price, currency, language,
                json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str),
            ),
        )
        return cur.fetchone()["id"]


def update_listing(
    conn: psycopg.Connection,
    listing_id: uuid.UUID,
    *,
    title: str,
    status: str,
    version: int,
    payload: Mapping,
) -> None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            UPDATE lst_listings
            SET title = %s, status = %s, version = %s, source_snapshot = %s::jsonb
            WHERE id = %s
            """,
            (
                title, status, version,
                json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str),
                listing_id,
            ),
        )


def upsert_precheck(
    conn: psycopg.Connection,
    *,
    target_id: uuid.UUID,
    version: int,
    items: list[dict],
    passed: bool,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO lst_prechecks (target_type, target_id, version, items, passed)
            VALUES ('listing', %s, %s, %s::jsonb, %s)
            ON CONFLICT (target_type, target_id, version)
            DO UPDATE SET items = EXCLUDED.items, passed = EXCLUDED.passed
            RETURNING id
            """,
            (target_id, version, json.dumps(items, ensure_ascii=False), passed),
        )
        return cur.fetchone()["id"]


def get_precheck(conn: psycopg.Connection, listing_id: uuid.UUID, version: int) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM lst_prechecks
            WHERE target_type = 'listing' AND target_id = %s AND version = %s
            """,
            (listing_id, version),
        )
        return cur.fetchone()


def list_listings(conn: psycopg.Connection, store_id: uuid.UUID, status: str | None) -> list[Mapping]:
    with _cursor(conn) as cur:
        if status is None:
            cur.execute(
                "SELECT * FROM lst_listings WHERE store_id = %s ORDER BY id DESC",
                (store_id,),
            )
        else:
            cur.execute(
                "SELECT * FROM lst_listings WHERE store_id = %s AND status = %s ORDER BY id DESC",
                (store_id, status),
            )
        return cur.fetchall()


def list_events(conn: psycopg.Connection, listing_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM core_events
            WHERE aggregate_type = 'listing' AND aggregate_id = %s
            ORDER BY occurred_at DESC LIMIT 100
            """,
            (listing_id,),
        )
        return cur.fetchall()
