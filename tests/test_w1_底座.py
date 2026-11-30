"""W1 底座验收：建表、事件只追加、任务队列三态与重试、重启接回、健康检查、CSV。"""

from __future__ import annotations

import json

import pytest

from core import db, events, workspace
from core.errors import BadRequest
from modules.m0_core import queue
from modules.m0_core.exporter import write_csv

CONTRACT_TABLES = {
    "workspaces", "products", "product_fields", "media_assets", "asset_lineage",
    "accounts", "stores", "listings", "publish_jobs", "content_items",
    "finance_accounts", "finance_entries", "metrics_daily", "tasks", "events", "llm_calls",
}


def test_schema_creates_all_contract_tables():
    rows = db.query("SELECT name FROM sqlite_master WHERE type='table'")
    names = {r["name"] for r in rows}
    assert CONTRACT_TABLES.issubset(names), CONTRACT_TABLES - names
    assert len(db.TABLE_NAMES) >= 16
    from core import schema_v2
    assert set(schema_v2.CORE_TABLES).issubset(names), set(schema_v2.CORE_TABLES) - names


@pytest.mark.parametrize("table", sorted(CONTRACT_TABLES - {"workspaces"}))
def test_every_business_table_has_workspace_id(table):
    cols = {c["name"]: c for c in db.table_info(table)}
    assert "workspace_id" in cols, f"{table} 缺 workspace_id"
    assert cols["workspace_id"]["dflt_value"] == "'demo'", f"{table} 默认值不是 'demo'"
    assert cols["workspace_id"]["notnull"] == 1, f"{table} workspace_id 没有 NOT NULL"


def test_events_append_only_and_dotted():
    first = events.emit("task.created", "task", 1, {"step": 1}, actor="test")
    second = events.emit("task.created", "task", 1, {"step": 2}, actor="test")
    assert second > first

    rows = events.list_events(limit=10)
    assert len(rows) == 2
    assert rows[0]["payload"]["step"] == 2  # 倒序，最新在前
    assert "payload_json" not in rows[0]  # 已解析成 payload

    with pytest.raises(BadRequest):
        events.emit("notdotted", "task", 1, {})

    # 只追加：模块不提供修改/删除入口
    for name in ("update_event", "delete_event", "edit_event"):
        assert not hasattr(events, name)


def test_task_lifecycle_writes_three_events(worker, wait):
    task = queue.enqueue("core.echo", {"hello": "world"})
    # worker 线程可能在 enqueue 返回前就完成；这是任务队列的正常竞态，
    # 生命周期仍由下面的事件断言保证，不把瞬时状态写死为 pending。
    assert task["status"] in ("pending", "running", "done")

    done = wait(task["id"])
    assert done["status"] == "done"
    assert done["attempts"] == 1
    assert done["payload"] == {"hello": "world"}

    types = [e["type"] for e in events.list_events(limit=20)]
    for expected in ("task.created", "task.started", "task.done"):
        assert expected in types, types


def test_task_retries_three_times_then_failed(worker, wait):
    task = queue.enqueue("core.boom", {"message": "验收用失败"})
    final = wait(task["id"], timeout=12.0, statuses=("failed",))
    assert final["status"] == "failed"
    assert final["attempts"] == 3

    rows = db.query("SELECT * FROM tasks WHERE id = ?", (task["id"],))
    assert rows[0]["attempts"] == 3

    types = [e["type"] for e in events.list_events(limit=30)]
    assert types.count("task.retry") == 2, types
    assert "task.failed" in types


def test_running_task_marked_interrupted_after_restart(wait):
    """v2 口径：重启把 running 标 interrupted，不自动重排（避免重复写数据）。"""
    queue.register_default_handlers()
    now = db.now_iso()
    task_id = db.execute(
        "INSERT INTO tasks (workspace_id, type, payload_json, status, attempts, created_at, updated_at) "
        "VALUES ('demo', 'core.echo', ?, 'running', 1, ?, ?)",
        (json.dumps({"after": "restart"}), now, now),
    )
    queue.start_worker()
    try:
        task = queue.get_task(task_id) or {}
    finally:
        queue.stop_worker()

    assert task["status"] == "interrupted"
    types = [e["type"] for e in events.list_events(limit=20)]
    assert "task.interrupted" in types, types


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.get_json()
    assert set(("ok", "db", "worker", "llm", "version")).issubset(body)
    assert body["db"]["ok"] is True
    assert body["worker"]["thread_alive"] is True
    assert body["llm"]["mode"] == "mock"
    assert body["version"]


def test_api_error_envelope(client):
    resp = client.post("/api/v1/m0/task_create", json={"type": "not.exists"})
    assert resp.status_code == 400
    body = resp.get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "E_TASK_NO_HANDLER"
    assert body["error"]["hint"]

    resp = client.get("/api/v1/m0/nope")
    body = resp.get_json()
    assert resp.status_code == 404
    assert body["ok"] is False
    assert body["error"]["code"] == "E_NOT_FOUND"


def test_workspace_switch_isolation(client):
    workspace.ensure_workspace("w_test", "测试租户")
    assert any(w["id"] == "w_test" for w in workspace.list_workspaces())

    own_ws = workspace.set_current_workspace("w_test")
    try:
        events.emit("workspace.probe", "workspace", "w_test", {"ok": True})
    finally:
        workspace.reset_workspace(own_ws)

    demo_rows = client.get("/api/v1/m0/events").get_json()["data"]
    assert all(row["workspace_id"] == "demo" for row in demo_rows)

    test_rows = client.get("/api/v1/m0/events", headers={"X-Workspace-Id": "w_test"}).get_json()["data"]
    assert len(test_rows) == 1
    assert test_rows[0]["workspace_id"] == "w_test"


def test_csv_export_and_download(client):
    events.emit("task.created", "task", 7, {"demo": "导出"})
    body = client.get("/api/v1/m0/export_csv?kind=events").get_json()
    assert body["ok"] is True
    info = body["data"]
    assert info["rows"] >= 1
    assert info["name"].endswith(".csv")

    from config import settings

    path = settings.EXPORT_DIR / info["name"]
    assert path.exists()
    content = path.read_text(encoding="utf-8-sig")
    assert "事件ID" in content
    assert "task.created" in content

    download = client.get(info["url"])
    assert download.status_code == 200
    assert download.headers["Content-Type"].startswith("text/csv")


def test_exporter_escapes_formula_injection(tmp_path):
    info = write_csv("注入测试", [("值", "v")], [{"v": "=cmd|' /C calc'!A0"}])
    from config import settings

    text = (settings.EXPORT_DIR / info["name"]).read_text(encoding="utf-8-sig")
    assert "'=cmd" in text
