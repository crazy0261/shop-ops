"""测试前置：切到临时库，强制 mock，不碰 data/ 里的演示库。

契约要求 `pytest tests/` 全绿；任何测试都不许发出真实模型请求。
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

_TMP = Path(tempfile.mkdtemp(prefix="workbench_test_"))
os.environ["WORKBENCH_DATA_DIR"] = str(_TMP / "data")
os.environ["WORKBENCH_DB_PATH"] = str(_TMP / "data" / "test.db")
os.environ["WORKBENCH_EXPORT_DIR"] = str(_TMP / "exports")
os.environ["WORKBENCH_EVIDENCE_DIR"] = str(_TMP / "evidence")
os.environ["WORKER_POLL_INTERVAL"] = "0.2"
os.environ["LLM_MODE"] = "mock"
os.environ["GUARD_PUBLISH_DAILY_LIMIT"] = "8"

import pytest  # noqa: E402

from core import db, llm  # noqa: E402
from core import schema_v2  # noqa: E402
from modules.m0_core import queue  # noqa: E402

BUSINESS_TABLES = tuple(
    t for t in (set(db.TABLE_NAMES) | set(schema_v2.ALL_TABLES))
    if t not in {"workspaces", "schema_meta"}
)


@pytest.fixture(autouse=True)
def clean_state():
    """每个用例前清空业务表，保证断言 count 时不被上一个用例污染。"""
    db.init_db()
    db.migrate()
    for table in BUSINESS_TABLES:
        db.execute(f"DELETE FROM {table}")
    llm.reset_failure_state()
    yield
    llm.reset_failure_state()


@pytest.fixture()
def worker():
    queue.register_default_handlers()
    queue.start_worker()
    try:
        yield queue
    finally:
        queue.stop_worker()


@pytest.fixture()
def client(worker):
    import server

    return server.app.test_client()


def wait_task(task_id: int, timeout: float = 8.0, statuses: tuple[str, ...] = ("done", "failed")) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = queue.get_task(task_id) or {}
        if last.get("status") in statuses:
            return last
        time.sleep(0.08)
    raise AssertionError(f"任务 #{task_id} 在 {timeout}s 内没到 {statuses}，当前 {last}")


@pytest.fixture()
def wait():
    return wait_task
