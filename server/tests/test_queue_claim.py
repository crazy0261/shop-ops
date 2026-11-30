"""票 08：行级租约领取，同一任务不会被重复领取。"""

from __future__ import annotations

import time
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.core import queue


@pytest.fixture()
def dsn() -> Iterator[str]:
    settings = load_settings()
    with psycopg.connect(settings.app_db_dsn) as conn:
        conn.execute("DELETE FROM core_tasks")
    yield settings.app_db_dsn
    with psycopg.connect(settings.app_db_dsn) as conn:
        conn.execute("DELETE FROM core_tasks")


def _enqueue(dsn: str, kind: str = "core.echo") -> object:
    conn = queue.connect(dsn)
    try:
        task_id = queue.enqueue(conn, kind=kind, payload={"n": 1})
        conn.commit()
    finally:
        conn.close()
    return task_id


def test_claim_moves_pending_to_running_with_lease(dsn: str) -> None:
    task_id = _enqueue(dsn)
    conn = queue.connect(dsn)
    try:
        task = queue.claim_one(conn, worker_id="w1")
        assert task is not None
        assert task["id"] == task_id

        row = conn.execute(
            "SELECT status, lease_owner, lease_until, heartbeat_at FROM core_tasks WHERE id = %s",
            (task_id,),
        ).fetchone()
        assert row["status"] == "running"
        assert row["lease_owner"] == "w1"
        assert row["lease_until"] is not None
        assert row["heartbeat_at"] is not None
    finally:
        conn.rollback()
        conn.close()


def test_same_task_cannot_be_claimed_twice(dsn: str) -> None:
    _enqueue(dsn)

    first = queue.connect(dsn)
    second = queue.connect(dsn)
    try:
        claimed = queue.claim_one(first, worker_id="w1")
        assert claimed is not None
        # 未提交时第二个人被 SKIP LOCKED 跳过。
        assert queue.claim_one(second, worker_id="w2") is None

        first.commit()
        # 提交后任务已是 running，第二次领取仍为空。
        second.rollback()
        assert queue.claim_one(second, worker_id="w2") is None
    finally:
        first.close()
        second.close()


def test_two_workers_get_distinct_tasks(dsn: str) -> None:
    ids = {_enqueue(dsn) for _ in range(5)}

    first = queue.connect(dsn)
    second = queue.connect(dsn)
    try:
        one = queue.claim_one(first, worker_id="w1")
        first.commit()
        two = queue.claim_one(second, worker_id="w2")
        second.commit()
    finally:
        first.close()
        second.close()

    assert one is not None and two is not None
    assert one["id"] != two["id"]
    assert {one["id"], two["id"]} <= ids


def test_empty_queue_returns_none_quickly(dsn: str) -> None:
    conn = queue.connect(dsn)
    try:
        started = time.monotonic()
        assert queue.claim_one(conn, worker_id="w1") is None
        elapsed = time.monotonic() - started
    finally:
        conn.rollback()
        conn.close()
    assert elapsed < 1.0


def test_publish_task_gets_single_attempt(dsn: str) -> None:
    _enqueue(dsn, kind="publish.execute")
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        row = conn.execute(
            "SELECT max_attempts FROM core_tasks WHERE kind = 'publish.execute'"
        ).fetchone()
    assert row[0] == 1
