"""B5A 资金仓储：成本卡、结算单、分录、对账批次与汇率。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import date

import psycopg
from psycopg.rows import dict_row


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


def get_store(conn: psycopg.Connection, store_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_stores WHERE id = %s", (store_id,))
        return cur.fetchone()


# --------------------------------------------------------------------------
# 成本卡
# --------------------------------------------------------------------------
def list_cost_cards(
    conn: psycopg.Connection, store_id: uuid.UUID, product_id: uuid.UUID | None = None
) -> list[Mapping]:
    with _cursor(conn) as cur:
        if product_id is None:
            cur.execute(
                """
                SELECT * FROM fin_cost_cards
                WHERE store_id = %s
                ORDER BY product_id, effective_date DESC
                """,
                (store_id,),
            )
        else:
            cur.execute(
                """
                SELECT * FROM fin_cost_cards
                WHERE store_id = %s AND product_id = %s
                ORDER BY effective_date DESC
                """,
                (store_id, product_id),
            )
        return cur.fetchall()


def upsert_cost_card(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    effective_date: date,
    purchase,
    first_leg,
    packing,
    source: str,
) -> tuple[uuid.UUID, bool]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO fin_cost_cards
                (store_id, product_id, effective_date, purchase, first_leg, packing, source)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (store_id, product_id, effective_date) DO UPDATE SET
                purchase = EXCLUDED.purchase,
                first_leg = EXCLUDED.first_leg,
                packing = EXCLUDED.packing,
                source = EXCLUDED.source
            RETURNING id, (xmax = 0) AS inserted
            """,
            (store_id, product_id, effective_date, purchase, first_leg, packing, source),
        )
        row = cur.fetchone()
        return row["id"], bool(row["inserted"])


# --------------------------------------------------------------------------
# 结算单
# --------------------------------------------------------------------------
def list_settlements(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    start: date | None = None,
    end: date | None = None,
) -> list[Mapping]:
    with _cursor(conn) as cur:
        if start is None or end is None:
            cur.execute(
                "SELECT * FROM fin_settlements WHERE store_id = %s ORDER BY period_start DESC",
                (store_id,),
            )
        else:
            cur.execute(
                """
                SELECT * FROM fin_settlements
                WHERE store_id = %s AND period_start <= %s AND period_end >= %s
                ORDER BY period_start, platform_no
                """,
                (store_id, end, start),
            )
        return cur.fetchall()


def upsert_settlement(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    platform_no: str,
    period_start: date,
    period_end: date,
    currency: str,
    gross,
    fee,
    refund,
    net,
    raw: Mapping,
) -> tuple[uuid.UUID, bool]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO fin_settlements
                (store_id, platform_no, period_start, period_end, currency,
                 gross, fee, refund, net, raw)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            ON CONFLICT (store_id, platform_no, period_start) DO UPDATE SET
                period_end = EXCLUDED.period_end,
                currency = EXCLUDED.currency,
                gross = EXCLUDED.gross,
                fee = EXCLUDED.fee,
                refund = EXCLUDED.refund,
                net = EXCLUDED.net,
                raw = EXCLUDED.raw
            RETURNING id, (xmax = 0) AS inserted
            """,
            (
                store_id,
                platform_no,
                period_start,
                period_end,
                currency,
                gross,
                fee,
                refund,
                net,
                json.dumps(dict(raw), ensure_ascii=False, default=str),
            ),
        )
        row = cur.fetchone()
        return row["id"], bool(row["inserted"])


# --------------------------------------------------------------------------
# 分录
# --------------------------------------------------------------------------
def list_entries(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    start: date | None = None,
    end: date | None = None,
) -> list[Mapping]:
    with _cursor(conn) as cur:
        if start is None or end is None:
            cur.execute(
                "SELECT * FROM fin_entries WHERE store_id = %s ORDER BY occurred_on DESC",
                (store_id,),
            )
        else:
            cur.execute(
                """
                SELECT * FROM fin_entries
                WHERE store_id = %s AND occurred_on BETWEEN %s AND %s
                ORDER BY occurred_on, id
                """,
                (store_id, start, end),
            )
        return cur.fetchall()


# --------------------------------------------------------------------------
# 对账批次（只读）
# --------------------------------------------------------------------------
def insert_run(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    period: str,
    total_count: int,
    matched_count: int,
    diff_counts: Mapping[str, int],
    details: list[dict],
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO fin_reconcile_runs
                (store_id, period, total_count, matched_count, diff_counts, details)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb)
            RETURNING id
            """,
            (
                store_id,
                period,
                total_count,
                matched_count,
                json.dumps(dict(diff_counts), ensure_ascii=False),
                json.dumps(details, ensure_ascii=False, default=str),
            ),
        )
        return cur.fetchone()["id"]


def get_run(conn: psycopg.Connection, run_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM fin_reconcile_runs WHERE id = %s", (run_id,))
        return cur.fetchone()


def list_runs(conn: psycopg.Connection, store_id: uuid.UUID, limit: int = 10) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM fin_reconcile_runs
            WHERE store_id = %s
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (store_id, limit),
        )
        return cur.fetchall()


# --------------------------------------------------------------------------
# 汇率（全局）
# --------------------------------------------------------------------------
def upsert_fx(
    conn: psycopg.Connection,
    *,
    base_currency: str,
    quote_currency: str,
    rate_date: date,
    rate,
    source: str,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO fin_fx_rates (base_currency, quote_currency, rate_date, rate, source)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (base_currency, quote_currency, rate_date) DO UPDATE SET
                rate = EXCLUDED.rate,
                source = EXCLUDED.source
            RETURNING id
            """,
            (base_currency, quote_currency, rate_date, rate, source),
        )
        return cur.fetchone()["id"]


def get_fx(
    conn: psycopg.Connection, *, base_currency: str, quote_currency: str, rate_date: date
) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM fin_fx_rates
            WHERE base_currency = %s AND quote_currency = %s AND rate_date = %s
            """,
            (base_currency, quote_currency, rate_date),
        )
        return cur.fetchone()


def list_fx(conn: psycopg.Connection, start: date | None = None, end: date | None = None) -> list[Mapping]:
    with _cursor(conn) as cur:
        if start is None or end is None:
            cur.execute("SELECT * FROM fin_fx_rates ORDER BY rate_date DESC LIMIT 200")
        else:
            cur.execute(
                """
                SELECT * FROM fin_fx_rates
                WHERE rate_date BETWEEN %s AND %s
                ORDER BY rate_date DESC
                """,
                (start, end),
            )
        return cur.fetchall()
