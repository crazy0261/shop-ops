"""B6C 票 03：30 秒扫描、每日日报、启动回填与回收幂等。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import date, timedelta

import psycopg
import pytest

from app.config import load_settings
from app.core import queue, scheduler

TODAY = date(2026, 12, 1)


@pytest.fixture()
def dsn() -> Iterator[str]:
    settings = load_settings()
    conn = psycopg.connect(settings.app_db_dsn)
    try:
        conn.execute(
            "TRUNCATE pub_events, pub_handoffs, pub_remote_status, pub_receipts, pub_authorizations, pub_plans CASCADE"
        )
        conn.execute(
            "TRUNCATE ins_gaps, ins_diagnostics, ins_reports, ins_metrics, ins_metric_imports CASCADE"
        )
        conn.execute("TRUNCATE fin_settlements CASCADE")
        conn.execute("DELETE FROM core_tasks")
        _cleanup_stores(conn)
        conn.commit()
    finally:
        conn.close()
    yield settings.app_db_dsn
    conn = psycopg.connect(settings.app_db_dsn)
    try:
        conn.execute("DELETE FROM core_tasks")
        _cleanup_stores(conn)
        conn.commit()
    finally:
        conn.close()


def _cleanup_stores(conn) -> None:
    targets = "SELECT id FROM cfg_stores WHERE alias LIKE 'S6%'"
    plans = f"SELECT id FROM pub_plans WHERE store_id IN ({targets})"
    reports = f"SELECT id FROM ins_reports WHERE store_id IN ({targets})"
    productions = f"SELECT id FROM cnt_productions WHERE store_id IN ({targets})"
    listings = f"SELECT id FROM lst_listings WHERE store_id IN ({targets})"
    # 只追加表不能 DELETE；测试库直接 TRUNCATE。
    conn.execute("TRUNCATE pub_events")
    conn.execute("TRUNCATE cnt_production_events")
    for table, column, ref in (
        ("pub_handoffs", "plan_id", plans),
        ("pub_remote_status", "plan_id", plans),
        ("pub_receipts", "plan_id", plans),
        ("pub_authorizations", "plan_id", plans),
        ("ins_diagnostics", "report_id", reports),
        ("lst_queue_items", "listing_id", listings),
    ):
        conn.execute(f"DELETE FROM {table} WHERE {column} IN ({ref})")
    for table in (
        "pub_plans",
        "ins_reports",
        "ins_metrics",
        "ins_gaps",
        "fin_entries",
        "fin_settlements",
        "fin_cost_cards",
        "lst_listings",
        "cnt_productions",
    ):
        conn.execute(f"DELETE FROM {table} WHERE store_id IN ({targets})")
    conn.execute(f"DELETE FROM cfg_credentials WHERE holder_id IN ({targets})")
    conn.execute("DELETE FROM cfg_stores WHERE alias LIKE 'S6%'")


def _store(conn) -> uuid.UUID:
    alias = "S6" + uuid.uuid4().hex[:6].upper()
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('调度店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()["id"]


def _due_plan(conn, store_id) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO pub_plans
            (store_id, account_id, plan_no, content_type, source_kind, local_status,
             version, channel, scheduled_at, timezone, country, payload)
        VALUES (%s, %s, %s, 'image', 'manual', 'authorized', 1, 'sandbox',
                now() - interval '10 seconds', 'UTC', 'US', '{}'::jsonb)
        RETURNING id
        """,
        (store_id, uuid.uuid4(), "S6-" + uuid.uuid4().hex[:8]),
    ).fetchone()["id"]


def _metric(conn, store_id, product_id, day) -> None:
    conn.execute(
        """
        INSERT INTO ins_metrics (store_id, product_id, stat_date, gmv, orders)
        VALUES (%s, %s, %s, 10, 2)
        """,
        (store_id, product_id, day),
    )


def test_publish_scan_is_idempotent(dsn: str) -> None:
    conn = queue.connect(dsn)
    try:
        store = _store(conn)
        plan_id = _due_plan(conn, store)
        conn.commit()
        first = scheduler.run_publish_scan(conn)
        conn.commit()
        assert first["processed"] == 1
        assert first["published"] == 1
        second = scheduler.run_publish_scan(conn)
        conn.commit()
        assert second["processed"] == 0
        status = conn.execute(
            "SELECT local_status FROM pub_plans WHERE id = %s", (plan_id,)
        ).fetchone()["local_status"]
        assert status == "to_verify"  # 图文沙箱落待核对
        receipts = conn.execute(
            "SELECT count(*) AS n FROM pub_receipts WHERE plan_id = %s", (plan_id,)
        ).fetchone()["n"]
        assert receipts == 1
    finally:
        conn.close()


def test_daily_report_same_store_day_has_one_row(dsn: str) -> None:
    conn = queue.connect(dsn)
    try:
        store = _store(conn)
        product = conn.execute(
            "INSERT INTO prd_products (title) VALUES ('调度商品') RETURNING id"
        ).fetchone()["id"]
        _metric(conn, store, product, date(2026, 11, 30))
        conn.commit()
        scheduler.run_daily_report(conn, store_id=store, today=TODAY)
        conn.commit()
        scheduler.run_daily_report(conn, store_id=store, today=TODAY)
        conn.commit()
        count = conn.execute(
            "SELECT count(*) AS n FROM ins_reports WHERE store_id = %s", (store,)
        ).fetchone()["n"]
        assert count == 1
    finally:
        conn.close()


def test_startup_interrupts_and_backfills_idempotently(dsn: str) -> None:
    conn = queue.connect(dsn)
    try:
        store = _store(conn)
        task_id = queue.enqueue(conn, kind="core.echo")
        conn.commit()
        claimed = queue.claim_one(conn, worker_id="w1")
        assert claimed is not None
        conn.commit()

        first = scheduler.run_startup(conn, today=TODAY)
        conn.commit()
        assert first["interrupted"] == 1
        assert any(item["store_id"] == str(store) for item in first["backfilled"])
        status = conn.execute(
            "SELECT status FROM core_tasks WHERE id = %s", (task_id,)
        ).fetchone()["status"]
        assert status == "interrupted"

        second = scheduler.run_startup(conn, today=TODAY)
        conn.commit()
        assert second["interrupted"] == 0
        for item in second["backfilled"]:
            assert item["created"] == []
        reports = conn.execute(
            "SELECT count(*) AS n FROM ins_reports WHERE store_id = %s AND report_date IN (%s, %s, %s)",
            (store, TODAY - timedelta(days=1), TODAY - timedelta(days=2), TODAY - timedelta(days=3)),
        ).fetchone()["n"]
        assert reports == 3
    finally:
        conn.close()
