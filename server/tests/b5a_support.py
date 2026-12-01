"""B5A 测试共用：清库、造店铺/商品/成本卡/结算单/分录/汇率。"""

from __future__ import annotations

import json
import uuid
from datetime import date

import psycopg

FIN_TABLES = (
    "fin_reconcile_runs",
    "fin_entries",
    "fin_settlements",
    "fin_accounts",
    "fin_cost_cards",
    "fin_fx_rates",
)


def clean(conn: psycopg.Connection) -> None:
    conn.execute("TRUNCATE " + ", ".join(FIN_TABLES) + " CASCADE")
    conn.execute("DELETE FROM cfg_stores WHERE alias LIKE 'F5%'")
    conn.commit()


def make_store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "F5" + uuid.uuid4().hex[:6].upper()
    return conn.execute(
        """
        INSERT INTO cfg_stores (name, alias, country, status)
        VALUES ('资金店', %s, 'US', 'enabled')
        RETURNING id
        """,
        (alias,),
    ).fetchone()[0]


def make_product(conn: psycopg.Connection, title: str = "资金商品") -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES (%s) RETURNING id", (title,)
    ).fetchone()[0]


def make_cost_card(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    *,
    effective_date: str,
    purchase: str = "20.00",
    first_leg: str = "5.00",
    packing: str = "5.00",
    source: str = "batch-1",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO fin_cost_cards
            (store_id, product_id, effective_date, purchase, first_leg, packing, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (store_id, product_id, effective_date, purchase, first_leg, packing, source),
    ).fetchone()[0]


def make_entry(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    *,
    amount: str,
    occurred_on: str,
    currency: str = "USD",
    entry_type: str = "settlement",
    source: str | None = None,
    fx_rate_used: str | None = None,
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO fin_entries
            (store_id, entry_type, amount, currency, occurred_on, fx_rate_used, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            store_id,
            entry_type,
            amount,
            currency,
            occurred_on,
            fx_rate_used,
            source or "e-" + uuid.uuid4().hex[:10],
        ),
    ).fetchone()[0]


def make_settlement(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    *,
    platform_no: str,
    period_start: str = "2026-11-01",
    period_end: str = "2026-11-30",
    currency: str = "USD",
    lines: list[dict],
) -> uuid.UUID:
    raw = {"lines": lines, "source": "test"}
    return conn.execute(
        """
        INSERT INTO fin_settlements
            (store_id, platform_no, period_start, period_end, currency, raw)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
        RETURNING id
        """,
        (store_id, platform_no, period_start, period_end, currency, json.dumps(raw)),
    ).fetchone()[0]


def make_fx(
    conn: psycopg.Connection,
    *,
    rate_date: str,
    rate: str = "7.20",
    base: str = "USD",
    quote_currency: str = "CNY",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO fin_fx_rates (base_currency, quote_currency, rate_date, rate, source)
        VALUES (%s, %s, %s, %s, 'test')
        RETURNING id
        """,
        (base, quote_currency, rate_date, rate),
    ).fetchone()[0]


def line(
    line_id: str,
    *,
    occurred_on: str = "2026-11-15",
    gross: str = "100.00",
    fee: str = "6.00",
    refund: str = "4.00",
    net: str = "90.00",
    currency: str = "USD",
    product_id: uuid.UUID | None = None,
) -> dict:
    return {
        "line_id": line_id,
        "occurred_on": occurred_on,
        "gross": gross,
        "fee": fee,
        "refund": refund,
        "net": net,
        "currency": currency,
        "product_id": None if product_id is None else str(product_id),
    }


def today_period() -> str:
    current = date.today()
    return f"{current.year:04d}-{current.month:02d}"
