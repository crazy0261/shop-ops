"""B6C 票 02：租约、心跳、回收上限、退避与重启语义。"""

from __future__ import annotations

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


def _enqueue(dsn: str, kind: str = "core.echo") -> str:
    conn = queue.connect(dsn)
    try:
        task_id = queue.enqueue(conn, kind=kind)
        conn.commit()
        return str(task_id)
    finally:
        conn.close()


def _row(dsn: str, task_id: str) -> dict:
    conn = queue.connect(dsn)
    try:
        return conn.execute("SELECT * FROM core_tasks WHERE id = %s", (task_id,)).fetchone()
    finally:
        conn.close()


def test_claim_is_exclusive_and_counts_attempts(dsn: str) -> None:
    task_id = _enqueue(dsn)
    first = queue.connect(dsn)
    second = queue.connect(dsn)
    try:
        claimed = queue.claim_one(first, worker_id="w1")
        assert claimed is not None
        assert queue.claim_one(second, worker_id="w2") is None
        first.commit()
    finally:
        first.close()
        second.close()
    row = _row(dsn, task_id)
    assert row["status"] == "running"
    assert row["attempts"] == 1


def test_heartbeat_renews_and_only_owner(dsn: str) -> None:
    task_id = _enqueue(dsn)
    conn = queue.connect(dsn)
    try:
        task = queue.claim_one(conn, worker_id="w1", lease_seconds=1)
        assert task is not None
        conn.commit()
        before = _row(dsn, task_id)["heartbeat_at"]
        assert queue.renew_lease(conn, task["id"], worker_id="w2") is False
        assert queue.renew_lease(conn, task["id"], worker_id="w1", lease_seconds=60) is True
        conn.commit()
        after = _row(dsn, task_id)["heartbeat_at"]
        assert after >= before
    finally:
        conn.close()


def test_reclaim_three_times_goes_dead(dsn: str) -> None:
    task_id = _enqueue(dsn)
    for count in range(1, 4):
        conn = queue.connect(dsn)
        try:
            task = queue.claim_one(conn, worker_id=f"w{count}")
            if task is None:
                conn.execute(
                    "UPDATE core_tasks SET lease_until = now() - interval '1 second' WHERE id = %s",
                    (task_id,),
                )
                conn.commit()
                task = queue.claim_one(conn, worker_id=f"w{count}")
            assert task is not None
            conn.execute(
                "UPDATE core_tasks SET lease_until = now() - interval '1 second' WHERE id = %s",
                (task_id,),
            )
            result = queue.reclaim_expired(conn)
            conn.commit()
            row = _row(dsn, task_id)
            assert row["reclaim_count"] == count
            if count < 3:
                assert task_id in result["requeued"]
                assert row["status"] == "pending"
                # 退避期内不可立即领取。
                assert queue.claim_one(conn, worker_id="early") is None
                conn.execute(
                    "UPDATE core_tasks SET lease_until = NULL WHERE id = %s", (task_id,)
                )
                conn.commit()
                assert row["attempts"] == count
            else:
                assert task_id in result["dead"]
                assert row["status"] == "dead"
        finally:
            conn.close()


def test_publish_task_fails_without_auto_retry(dsn: str) -> None:
    task_id = _enqueue(dsn, "publish.execute")
    conn = queue.connect(dsn)
    try:
        task = queue.claim_one(conn, worker_id="w1")
        assert task is not None
        assert task["max_attempts"] == 1
        queue.fail_task(conn, task["id"], error_kind="PublishError", message="平台拒绝")
        conn.commit()
        row = _row(dsn, task_id)
        assert row["status"] == "failed"
        assert row["error_kind"] == "PublishError"
        assert queue.claim_one(conn, worker_id="w2") is None
        # 人工重排：尝试清零，回收次数保留。
        assert queue.retry_task(conn, task["id"]) is True
        conn.commit()
        retried = _row(dsn, task_id)
        assert retried["status"] == "pending"
        assert retried["attempts"] == 0
        assert retried["reclaim_count"] == 0
    finally:
        conn.close()


def test_restart_interrupts_running_without_auto_rerun(dsn: str) -> None:
    task_id = _enqueue(dsn)
    conn = queue.connect(dsn)
    try:
        task = queue.claim_one(conn, worker_id="w1")
        assert task is not None
        conn.commit()
        assert queue.interrupt_running(conn) == 1
        conn.commit()
        row = _row(dsn, task_id)
        assert row["status"] == "interrupted"
        assert queue.claim_one(conn, worker_id="w2") is None
        assert queue.retry_task(conn, task["id"]) is True
        conn.commit()
        assert _row(dsn, task_id)["status"] == "pending"
    finally:
        conn.close()


def test_backoff_is_exponential_with_cap() -> None:
    assert queue.backoff_seconds(1) == 2
    assert queue.backoff_seconds(3) == 8
    assert queue.backoff_seconds(20) == 300
