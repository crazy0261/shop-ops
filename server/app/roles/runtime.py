"""三个角色共用的启动逻辑：读配置、连库、打印角色日志、响应退出信号。"""

from __future__ import annotations

import os
import signal
import sys
import time

import psycopg

from app.config import ConfigError, Settings, load_settings


def require_settings() -> Settings | None:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return None
    from app.core import crypto

    try:
        crypto.require_ready()
    except crypto.CryptoUnavailable as exc:
        print(f"crypto.unavailable: {exc}", file=sys.stderr)
        return None
    return settings


def database_name(settings: Settings) -> str | None:
    try:
        with psycopg.connect(settings.app_db_dsn) as conn:
            row = conn.execute("select current_database()").fetchone()
            return str(row[0]) if row else None
    except psycopg.Error as exc:
        print(f"config.db_unreachable: {exc}".strip(), file=sys.stderr)
        return None


def announce(role: str, db_name: str) -> None:
    print(f"role={role} started db={db_name}", flush=True)


def serve_queue(role: str, db_name: str, dsn: str) -> int:
    """B6C worker：租约领取 + 心跳续租 + 处理器路由 + 失败不重试。"""
    import threading

    from app.core import handlers, queue

    announce(role, db_name)
    worker_id = f"{role}:{os.getpid()}"
    lease_seconds = 60
    running = True

    def _stop(signum: int, _frame: object) -> None:
        nonlocal running
        running = False
        print(f"role={role} stopping signal={signum}", flush=True)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    while running:
        claimed = False
        try:
            conn = queue.connect(dsn)
            try:
                task = queue.claim_one(conn, worker_id=worker_id, lease_seconds=lease_seconds)
                if task is not None:
                    claimed = True
                    print(f"role={role} claimed task={task['id']}", flush=True)
                    stop_heartbeat = threading.Event()

                    def _heartbeat(task_id=task["id"], stop=stop_heartbeat) -> None:
                        beat = queue.connect(dsn)
                        try:
                            while not stop.wait(lease_seconds / 3):
                                if not queue.renew_lease(
                                    beat,
                                    task_id,
                                    worker_id=worker_id,
                                    lease_seconds=lease_seconds,
                                ):
                                    break
                                beat.commit()
                        finally:
                            beat.close()

                    thread = threading.Thread(target=_heartbeat, daemon=True)
                    thread.start()
                    try:
                        handler = handlers.HANDLERS.get(task["kind"])
                        if handler is None:
                            raise LookupError(f"未注册的任务类型：{task['kind']}")
                        handler(conn, task)
                        queue.complete(conn, task["id"])
                    except Exception as exc:  # noqa: BLE001 - 失败原因要落库
                        queue.fail_task(
                            conn,
                            task["id"],
                            error_kind=type(exc).__name__,
                            message=str(exc),
                        )
                    finally:
                        stop_heartbeat.set()
                        thread.join(timeout=1)
                conn.commit()
            finally:
                conn.close()
        except psycopg.Error as exc:
            print(f"role={role} queue_error: {type(exc).__name__}", file=sys.stderr, flush=True)
            time.sleep(1.0)
        if not claimed:
            time.sleep(0.5)

    print(f"role={role} stopped", flush=True)
    return 0


def serve_idle(role: str, db_name: str) -> int:
    """B0 的 worker / scheduler 只验证进程与数据库，业务循环留到后续批次。"""
    announce(role, db_name)
    running = True

    def _stop(signum: int, _frame: object) -> None:
        nonlocal running
        running = False
        print(f"role={role} stopping signal={signum}", flush=True)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while running:
        time.sleep(0.2)
    print(f"role={role} stopped", flush=True)
    return 0
