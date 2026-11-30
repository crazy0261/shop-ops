"""P0 · v2 底座验收 8 条：空库表齐、版本/备份、事件、任务、健康与错误信封。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import db, events, schema_v2
from core.errors import DBError
from modules.m0_core import queue


def _fresh_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def test_empty_db_has_all_core_tables(tmp_path):
    conn = _fresh_db(tmp_path / "empty.db")
    try:
        schema_v2.apply(conn, tmp_path / "empty.db", backup=False)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert len(schema_v2.CORE_TABLES) == 23
        assert set(schema_v2.CORE_TABLES).issubset(names)
        assert set(schema_v2.ALL_TABLES).issubset(names)
        assert schema_v2.verify(conn)["ok"] is True
    finally:
        conn.close()


def test_schema_meta_and_user_version_are_idempotent(tmp_path):
    path = tmp_path / "idem.db"
    conn = _fresh_db(path)
    try:
        first = schema_v2.apply(conn, path, backup=False)
        second = schema_v2.apply(conn, path, backup=False)
        assert first["to"] >= 2 and second["to"] >= 2
        assert second["applied_tables"] == []
        rows = conn.execute("SELECT version, note FROM schema_meta ORDER BY id").fetchall()
        assert rows and rows[-1][0] >= 2
    finally:
        conn.close()


def test_migration_backs_up_and_keeps_legacy_rows(tmp_path):
    path = tmp_path / "legacy.db"
    conn = _fresh_db(path)
    try:
        from core import db as legacy_db
        for ddl in legacy_db.DDL:
            conn.execute(ddl)
        conn.execute(
            "INSERT INTO products (workspace_id, source_type, title, status, is_test, created_at, updated_at) "
            "VALUES ('demo', 'manual', '旧库商品', 'draft', 1, '2026-01-01T00:00:00+08:00', '2026-01-01T00:00:00+08:00')"
        )
        conn.commit()
        report = schema_v2.apply(conn, path, backup=True)
        assert report["backup"] and Path(report["backup"]).exists()
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 1
        assert "v2" in (conn.execute("SELECT note FROM schema_meta ORDER BY id DESC LIMIT 1").fetchone()[0])
    finally:
        conn.close()


def test_events_append_only_and_ten_events_query():
    for i in range(10):
        events.emit("p0.check", "task", i, {"i": i}, actor="pytest")
    rows = events.list_events(limit=10)
    assert len(rows) == 10
    assert rows[0]["payload"]["i"] == 9
    with pytest.raises(Exception):
        events.emit("badtype", "task", 1, {})


def test_task_pending_to_running_to_done(worker, wait):
    task = queue.enqueue("core.echo", {"p0": "done"})
    assert task["status"] == "pending"
    done = wait(task["id"])
    assert done["status"] == "done"
    assert done["result"]["echo"]["p0"] == "done"
    assert done["finished_at"]


def test_restart_marks_running_interrupted():
    now = db.now_iso()
    task_id = db.execute(
        "INSERT INTO tasks (workspace_id, type, payload_json, status, attempts, created_at, updated_at) "
        "VALUES ('demo', 'core.echo', '{}', 'running', 1, ?, ?)",
        (now, now),
    )
    queue.start_worker()
    try:
        task = queue.get_task(task_id) or {}
    finally:
        queue.stop_worker()
    assert task["status"] == "interrupted"
    assert "task.interrupted" in [e["type"] for e in events.list_events(limit=5)]


def test_health_and_error_envelope(client):
    health = client.get("/health").get_json()
    assert health["ok"] is True
    assert health["db"]["ok"] is True
    assert health["db"]["tables"] >= len(schema_v2.CORE_TABLES)
    assert health["worker"]["thread_alive"] is True

    body = client.post("/api/v1/m0/task_create", json={"type": "not.exists"}).get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "E_TASK_NO_HANDLER"
    assert body["error"]["hint"]

    success = client.get("/api/v1/m0/llm_task_types").get_json()
    assert success["ok"] is True and "meta" in success and "data" in success


def test_migration_failure_rolls_back_without_half_schema(tmp_path, monkeypatch):
    path = tmp_path / "broken.db"
    conn = _fresh_db(path)
    try:
        monkeypatch.setattr(schema_v2, "CREATE_STATEMENTS", ("CREATE TABLE broken_table (",))
        with pytest.raises(sqlite3.Error):
            schema_v2.apply(conn, path, backup=False)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "sourcing_offers" not in names
    finally:
        conn.close()
