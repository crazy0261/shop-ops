"""B2 定价仓储：统一用 dict_row 游标，避免连接工厂差异。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

import psycopg
from psycopg.rows import dict_row


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


def list_products(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT id, title FROM prd_products WHERE workspace_id = %s ORDER BY created_at, id",
            (workspace_id,),
        )
        return cur.fetchall()


def get_cost_card(
    conn: psycopg.Connection,
    product_id: uuid.UUID,
    store_id: uuid.UUID | None,
) -> Mapping | None:
    """按店覆盖优先，其次默认卡；同层取最新更新的一张。"""
    with _cursor(conn) as cur:
        if store_id is None:
            cur.execute(
                """
                SELECT * FROM prc_cost_cards
                WHERE product_id = %s AND store_id IS NULL
                ORDER BY updated_at DESC LIMIT 1
                """,
                (product_id,),
            )
        else:
            cur.execute(
                """
                SELECT * FROM prc_cost_cards
                WHERE product_id = %s AND (store_id = %s OR store_id IS NULL)
                ORDER BY (store_id IS NOT NULL) DESC, updated_at DESC
                LIMIT 1
                """,
                (product_id, store_id),
            )
        return cur.fetchone()


def get_market_input(conn: psycopg.Connection, product_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM prc_market_inputs WHERE product_id = %s", (product_id,)
        )
        return cur.fetchone()


def get_run_by_fingerprint(
    conn: psycopg.Connection, workspace_id: uuid.UUID, fingerprint: str
) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM prc_runs WHERE workspace_id = %s AND fingerprint = %s",
            (workspace_id, fingerprint),
        )
        return cur.fetchone()


def insert_run(
    conn: psycopg.Connection,
    *,
    workspace_id: uuid.UUID,
    fingerprint: str,
    weights: Mapping,
    product_count: int,
    missing_count: int,
    has_demo: bool,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO prc_runs
                (workspace_id, fingerprint, weights, product_count, missing_count, has_demo)
            VALUES (%s, %s, %s::jsonb, %s, %s, %s)
            RETURNING id
            """,
            (
                workspace_id,
                fingerprint,
                json.dumps(weights, ensure_ascii=False, sort_keys=True),
                product_count,
                missing_count,
                has_demo,
            ),
        )
        return cur.fetchone()["id"]


def insert_decision(
    conn: psycopg.Connection,
    *,
    run_id: uuid.UUID,
    product_id: uuid.UUID,
    margin_score,
    compete_score,
    content_score,
    total_score,
    verdict: str | None,
    hard_gate_hit: bool,
    capped_reason: str | None,
    detail: Mapping,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO prc_decisions
                (run_id, product_id, margin_score, compete_score, content_score,
                 total_score, verdict, hard_gate_hit, capped_reason, detail)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (
                run_id,
                product_id,
                margin_score,
                compete_score,
                content_score,
                total_score,
                verdict,
                hard_gate_hit,
                capped_reason,
                json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str),
            ),
        )
        return cur.fetchone()["id"]


def product_exists(conn: psycopg.Connection, product_id: uuid.UUID) -> bool:
    with _cursor(conn) as cur:
        cur.execute("SELECT 1 FROM prd_products WHERE id = %s", (product_id,))
        return cur.fetchone() is not None


def upsert_cost_card(
    conn: psycopg.Connection,
    *,
    product_id: uuid.UUID,
    store_id: uuid.UUID | None,
    values: Mapping,
    breakeven,
) -> uuid.UUID:
    existing = get_cost_card(conn, product_id, store_id)
    if existing is not None and existing["store_id"] == store_id:
        with _cursor(conn) as cur:
            cur.execute(
                """
                UPDATE prc_cost_cards SET
                    purchase = %s, first_leg = %s, last_leg = %s,
                    commission = %s, ads = %s, return_loss = %s,
                    billable_weight = %s, breakeven = %s, weight_basis = %s,
                    updated_at = now()
                WHERE id = %s
                RETURNING id
                """,
                (
                    values["purchase"], values["first_leg"], values["last_leg"],
                    values["commission"], values["ads"], values["return_loss"],
                    values["billable_weight"], breakeven, values["weight_basis"],
                    existing["id"],
                ),
            )
            return cur.fetchone()["id"]
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO prc_cost_cards
                (product_id, store_id, purchase, first_leg, last_leg,
                 commission, ads, return_loss, billable_weight, breakeven, weight_basis)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                product_id, store_id,
                values["purchase"], values["first_leg"], values["last_leg"],
                values["commission"], values["ads"], values["return_loss"],
                values["billable_weight"], breakeven, values["weight_basis"],
            ),
        )
        return cur.fetchone()["id"]


def upsert_market_input(
    conn: psycopg.Connection, *, product_id: uuid.UUID, values: Mapping
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO prc_market_inputs
                (product_id, market_price, category_fee_rate, same_sku_supply,
                 price_band, review_barrier, visual_score, scene_count,
                 pain_keywords, source)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
            ON CONFLICT (product_id) DO UPDATE SET
                market_price = EXCLUDED.market_price,
                category_fee_rate = EXCLUDED.category_fee_rate,
                same_sku_supply = EXCLUDED.same_sku_supply,
                price_band = EXCLUDED.price_band,
                review_barrier = EXCLUDED.review_barrier,
                visual_score = EXCLUDED.visual_score,
                scene_count = EXCLUDED.scene_count,
                pain_keywords = EXCLUDED.pain_keywords,
                source = EXCLUDED.source,
                updated_at = now()
            RETURNING id
            """,
            (
                product_id, values["market_price"], values["category_fee_rate"],
                values["same_sku_supply"], values["price_band"], values["review_barrier"],
                values["visual_score"], values["scene_count"],
                json.dumps(values["pain_keywords"], ensure_ascii=False),
                json.dumps(values["source"], ensure_ascii=False),
            ),
        )
        return cur.fetchone()["id"]


def get_run(conn: psycopg.Connection, run_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM prc_runs WHERE id = %s", (run_id,))
        return cur.fetchone()


def latest_decision(
    conn: psycopg.Connection, product_id: uuid.UUID
) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT d.*, r.fingerprint, r.weights
            FROM prc_decisions d
            JOIN prc_runs r ON r.id = d.run_id
            WHERE d.product_id = %s
            ORDER BY r.created_at DESC
            LIMIT 1
            """,
            (product_id,),
        )
        return cur.fetchone()


def list_decisions(conn: psycopg.Connection, run_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT d.*, p.title AS product_title
            FROM prc_decisions d
            JOIN prd_products p ON p.id = d.product_id
            WHERE d.run_id = %s
            ORDER BY d.total_score DESC NULLS LAST, d.product_id
            """,
            (run_id,),
        )
        return cur.fetchall()
