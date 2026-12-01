"""B5B 测试共用：清库、造店铺/商品/指标与退款来源。"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import psycopg

INS_TABLES = (
    "ins_gaps",
    "ins_diagnostics",
    "ins_reports",
    "ins_metrics",
    "ins_metric_imports",
)


def clean(conn: psycopg.Connection) -> None:
    conn.execute("TRUNCATE " + ", ".join(INS_TABLES) + " CASCADE")
    conn.execute("TRUNCATE fin_settlements CASCADE")
    conn.execute("DELETE FROM cfg_stores WHERE alias LIKE 'F7%'")
    conn.commit()


def make_store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "F7" + uuid.uuid4().hex[:6].upper()
    return conn.execute(
        """
        INSERT INTO cfg_stores (name, alias, country, status)
        VALUES ('洞察店', %s, 'US', 'enabled')
        RETURNING id
        """,
        (alias,),
    ).fetchone()[0]


def make_product(conn: psycopg.Connection, title: str = "洞察商品") -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES (%s) RETURNING id", (title,)
    ).fetchone()[0]


def make_metric(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    day: date | str,
    *,
    gmv=None,
    orders=None,
    ad_gmv=None,
    ad_spend=None,
    visitors=None,
    source_row: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO ins_metrics
            (store_id, product_id, stat_date, gmv, orders, ad_gmv, ad_spend, visitors, source_row)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (store_id, product_id, stat_date) DO UPDATE SET
            gmv = EXCLUDED.gmv,
            orders = EXCLUDED.orders,
            ad_gmv = EXCLUDED.ad_gmv,
            ad_spend = EXCLUDED.ad_spend,
            visitors = EXCLUDED.visitors,
            source_row = EXCLUDED.source_row
        """,
        (
            store_id,
            product_id,
            day,
            gmv,
            orders,
            ad_gmv,
            ad_spend,
            visitors,
            source_row or f"md#{uuid.uuid4().hex[:6]}",
        ),
    )


def make_refund_settlement(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    *,
    day: date | str,
    refund: str,
    gmv: str = "1000.00",
) -> uuid.UUID:
    import json

    raw = {
        "lines": [
            {
                "line_id": "L1",
                "occurred_on": str(day),
                "gross": gmv,
                "fee": "0.00",
                "refund": refund,
                "net": gmv,
                "currency": "USD",
            }
        ]
    }
    return conn.execute(
        """
        INSERT INTO fin_settlements
            (store_id, platform_no, period_start, period_end, currency, raw)
        VALUES (%s, %s, %s, %s, 'USD', %s::jsonb)
        RETURNING id
        """,
        (store_id, "S-" + uuid.uuid4().hex[:8], day, day, json.dumps(raw)),
    ).fetchone()[0]


def days_before(day: date, count: int) -> list[date]:
    return [day - timedelta(days=offset) for offset in range(count)]
