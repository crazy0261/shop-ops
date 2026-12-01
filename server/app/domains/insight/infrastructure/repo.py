"""B5B 经营洞察仓储：指标、导入批次、日报、诊断与缺口。"""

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


def get_product(conn: psycopg.Connection, product_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM prd_products WHERE id = %s", (product_id,))
        return cur.fetchone()


def product_by_sku(conn: psycopg.Connection, store_id: uuid.UUID, sku: str) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT v.product_id
            FROM prd_variants v
            WHERE v.merchant_sku = %s
            LIMIT 1
            """,
            (sku,),
        )
        return cur.fetchone()


# --------------------------------------------------------------------------
# 导入批次与指标
# --------------------------------------------------------------------------
def insert_import(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    filename: str,
    mapping_version: str,
    rows: int,
    missing_columns: list[str],
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO ins_metric_imports
                (store_id, filename, mapping_version, rows, missing_columns)
            VALUES (%s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (store_id, filename, mapping_version, rows, json.dumps(missing_columns)),
        )
        return cur.fetchone()["id"]


def upsert_metric(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    stat_date: date,
    gmv,
    orders,
    ad_gmv,
    ad_spend,
    visitors,
    source_row: str | None,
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
        (store_id, product_id, stat_date, gmv, orders, ad_gmv, ad_spend, visitors, source_row),
    )


def list_metrics(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    start: date | None = None,
    end: date | None = None,
) -> list[Mapping]:
    with _cursor(conn) as cur:
        if start is None or end is None:
            cur.execute(
                "SELECT * FROM ins_metrics WHERE store_id = %s ORDER BY stat_date DESC",
                (store_id,),
            )
        else:
            cur.execute(
                """
                SELECT * FROM ins_metrics
                WHERE store_id = %s AND stat_date BETWEEN %s AND %s
                ORDER BY stat_date, product_id
                """,
                (store_id, start, end),
            )
        return cur.fetchall()


def metrics_on(conn: psycopg.Connection, store_id: uuid.UUID, day: date) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM ins_metrics WHERE store_id = %s AND stat_date = %s",
            (store_id, day),
        )
        return cur.fetchall()


# --------------------------------------------------------------------------
# 日报
# --------------------------------------------------------------------------
def upsert_report(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    report_date: date,
    status: str,
    baseline_meta: Mapping,
) -> tuple[uuid.UUID, bool]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO ins_reports (store_id, report_date, baseline_meta, status)
            VALUES (%s, %s, %s::jsonb, %s)
            ON CONFLICT (store_id, report_date) DO UPDATE SET
                baseline_meta = EXCLUDED.baseline_meta,
                status = EXCLUDED.status,
                created_at = now()
            RETURNING id, (xmax = 0) AS inserted
            """,
            (store_id, report_date, json.dumps(dict(baseline_meta), default=str), status),
        )
        row = cur.fetchone()
        return row["id"], bool(row["inserted"])


def delete_diagnostics(conn: psycopg.Connection, report_id: uuid.UUID) -> None:
    conn.execute("DELETE FROM ins_diagnostics WHERE report_id = %s", (report_id,))


def insert_diagnostic(
    conn: psycopg.Connection, report_id: uuid.UUID, diagnostic: Mapping
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO ins_diagnostics
                (report_id, rule_code, level, metric, current_value, baseline_value,
                 delta, source_row, advice)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                report_id,
                diagnostic["rule_code"],
                diagnostic["level"],
                diagnostic.get("metric"),
                diagnostic.get("current_value"),
                diagnostic.get("baseline_value"),
                diagnostic.get("delta"),
                diagnostic.get("source_row"),
                diagnostic.get("advice"),
            ),
        )
        return cur.fetchone()["id"]


def get_report(conn: psycopg.Connection, store_id: uuid.UUID, report_date: date) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM ins_reports WHERE store_id = %s AND report_date = %s",
            (store_id, report_date),
        )
        return cur.fetchone()


def list_reports(conn: psycopg.Connection, store_id: uuid.UUID, limit: int = 10) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM ins_reports
            WHERE store_id = %s
            ORDER BY report_date DESC
            LIMIT %s
            """,
            (store_id, limit),
        )
        return cur.fetchall()


def list_diagnostics(conn: psycopg.Connection, report_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM ins_diagnostics WHERE report_id = %s ORDER BY level, id",
            (report_id,),
        )
        return cur.fetchall()


def get_diagnostic(conn: psycopg.Connection, diagnostic_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT d.*, r.store_id, r.report_date, r.baseline_meta
            FROM ins_diagnostics d
            JOIN ins_reports r ON r.id = d.report_id
            WHERE d.id = %s
            """,
            (diagnostic_id,),
        )
        return cur.fetchone()


# --------------------------------------------------------------------------
# 缺口
# --------------------------------------------------------------------------
def upsert_gap(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    report_date: date,
    kind: str,
    detail: str | None,
) -> None:
    conn.execute(
        """
        INSERT INTO ins_gaps (store_id, report_date, kind, detail)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (store_id, report_date, kind) DO UPDATE SET detail = EXCLUDED.detail
        """,
        (store_id, report_date, kind, detail),
    )


def list_gaps(conn: psycopg.Connection, store_id: uuid.UUID, report_date: date) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM ins_gaps WHERE store_id = %s AND report_date = %s ORDER BY kind",
            (store_id, report_date),
        )
        return cur.fetchall()


# --------------------------------------------------------------------------
# 退款数据来自 ⑥ 结算单明细（只读）
# --------------------------------------------------------------------------
def refund_on(conn: psycopg.Connection, store_id: uuid.UUID, day: date):
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT COALESCE(SUM((line->>'refund')::numeric), 0) AS refund
            FROM fin_settlements s,
                 jsonb_array_elements(s.raw->'lines') AS line
            WHERE s.store_id = %s AND (line->>'occurred_on')::date = %s
            """,
            (store_id, day),
        )
        row = cur.fetchone()
        return None if row is None else row["refund"]
