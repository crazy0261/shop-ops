"""B6C 调度：30 秒扫描、每日 09:00 日报、启动回填与回收。"""

from __future__ import annotations

import signal
import time
from datetime import date, datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from app.core import queue


def _connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row)


def run_publish_scan(conn: psycopg.Connection, now: datetime | None = None) -> dict:
    """每 30 秒：取到点已授权计划；同计划同版本只处理一次（状态机幂等）。"""
    from app.domains.publish.application import service as publish_service

    return publish_service.scan_due(conn, now)


def run_daily_report(
    conn: psycopg.Connection,
    *,
    store_id,
    today: date | None = None,
) -> dict:
    """每日 09:00：生成 T-1 日报；同店同日 upsert，只有一份。"""
    from app.domains.insight.application import service as insight_service

    moment = today or date.today()
    return insight_service.generate(
        conn, store_id=store_id, report_date=moment - timedelta(days=1),
        today=moment,
    )


def list_store_ids(conn: psycopg.Connection) -> list:
    rows = conn.execute("SELECT id FROM cfg_stores ORDER BY created_at").fetchall()
    return [row["id"] for row in rows]


def run_daily_reports(conn: psycopg.Connection, today: date | None = None) -> dict:
    moment = today or date.today()
    generated = []
    for store_id in list_store_ids(conn):
        report = run_daily_report(conn, store_id=store_id, today=moment)
        generated.append({"store_id": str(store_id), "report_date": report["report_date"]})
    return {"generated": generated}


def run_startup(conn: psycopg.Connection, today: date | None = None) -> dict:
    """启动：残留运行置中断；超时租约回收；最近 3 天日报幂等回填。"""
    from app.domains.insight.application import service as insight_service

    interrupted = queue.interrupt_running(conn)
    reclaimed = queue.reclaim_expired(conn)
    backfilled = []
    moment = today or date.today()
    for store_id in list_store_ids(conn):
        result = insight_service.backfill(conn, store_id=store_id, today=moment)
        backfilled.append({"store_id": str(store_id), **result})
    return {
        "interrupted": interrupted,
        "reclaimed": reclaimed,
        "backfilled": backfilled,
    }


def run(dsn: str) -> int:
    """scheduler 主循环：启动一次 + 每 30 秒扫描 + 每日 09:00 日报。"""
    from app.roles.runtime import announce

    announce("scheduler", "shopops")
    running = True

    def _stop(signum: int, _frame: object) -> None:
        nonlocal running
        running = False
        print(f"role=scheduler stopping signal={signum}", flush=True)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    last_day: str | None = None
    try:
        conn = _connect(dsn)
        try:
            startup = run_startup(conn)
            conn.commit()
            print(f"role=scheduler startup={startup}", flush=True)
        finally:
            conn.close()
    except psycopg.Error as exc:
        print(f"role=scheduler startup_error: {type(exc).__name__}", flush=True)

    while running:
        try:
            conn = _connect(dsn)
            try:
                result = run_publish_scan(conn)
                from app.domains.platform.application import service as platform_service

                platform_service.capture_health_if_due(conn)
                conn.commit()
                today = datetime.now(timezone.utc).date()
                if datetime.now(timezone.utc).hour == 9 and last_day != today.isoformat():
                    run_daily_reports(conn, today)
                    conn.commit()
                    last_day = today.isoformat()
            finally:
                conn.close()
        except psycopg.Error as exc:
            print(f"role=scheduler scan_error: {type(exc).__name__}", flush=True)
        time.sleep(30)

    print("role=scheduler stopped", flush=True)
    return 0
