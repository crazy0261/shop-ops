"""W1 任务队列：tasks 表 + 单进程 worker 线程。

状态机：pending -> running -> done / failed（失败自动回 pending，最多 attempts=3 次）
- 每个状态迁移都落 events（task.created / task.started / task.retry / task.done / task.failed）
- 重启时把上次残留的 running 任务标 interrupted（task.interrupted），不自动重排
- 下游模块用 register_handler("m3.listing_copy", fn) 挂自己的业务处理，不许另起线程池
"""

from __future__ import annotations

import json
import threading
import time
import traceback
from typing import Any, Callable

from config import settings
from core import db, events, workspace
from core.errors import AppError, BadRequest, NotFound

Handler = Callable[[dict], dict]

HANDLERS: dict[str, Handler] = {}
_worker_lock = threading.RLock()
_stop_event = threading.Event()
_state: dict[str, Any] = {
    "thread": None,
    "started_at": None,
    "last_poll_at": None,
    "processed": 0,
    "failed": 0,
    "requeued": 0,
}


# ---------------------------------------------------------------- 注册与入队

def register_handler(task_type: str, fn: Handler) -> None:
    """下游模块挂处理器。同名重复注册会覆盖，方便开发期热改。"""
    if not task_type or "." not in task_type:
        raise BadRequest(
            f"任务类型必须是点分格式：{task_type!r}",
            "用 <模块>.<动作>，如 m3.listing_copy、m6.publish_job",
            code="E_TASK_TYPE",
        )
    HANDLERS[task_type] = fn


def handler_table() -> list[dict]:
    return [
        {"type": key, "description": (fn.__doc__ or "").strip().splitlines()[0] if fn.__doc__ else ""}
        for key, fn in sorted(HANDLERS.items())
    ]


def enqueue(task_type: str, payload: dict | str | None = None, workspace_id: str | None = None,
            actor: str = "api") -> dict:
    if task_type not in HANDLERS:
        known = ", ".join(sorted(HANDLERS)) or "无"
        raise BadRequest(
            f"没有注册的任务类型：{task_type}",
            f"已注册：{known}；下游模块要先 register_handler 再入队",
            code="E_TASK_NO_HANDLER",
        )
    ws = workspace_id or workspace.current_workspace()
    payload_text = _dump(payload)
    ts = db.now_iso()
    task_id = db.execute(
        "INSERT INTO tasks (workspace_id, type, payload_json, status, attempts, created_at, updated_at) "
        "VALUES (?, ?, ?, 'pending', 0, ?, ?)",
        (ws, task_type, payload_text, ts, ts),
    )
    events.emit("task.created", "task", task_id, {"type": task_type}, actor=actor, workspace_id=ws)
    return get_task(task_id, ws) or {}


def get_task(task_id: int, workspace_id: str | None = None) -> dict | None:
    if workspace_id:
        row = db.query_one("SELECT * FROM tasks WHERE id = ? AND workspace_id = ?", (int(task_id), workspace_id))
    else:
        row = db.query_one("SELECT * FROM tasks WHERE id = ?", (int(task_id),))
    return _hydrate(row)


def list_tasks(status: str | None = None, page: int = 1, size: int = 50,
               workspace_id: str | None = None) -> tuple[list[dict], int]:
    ws = workspace_id or workspace.current_workspace()
    where = "WHERE workspace_id = ?"
    params: list[Any] = [ws]
    if status:
        where += " AND status = ?"
        params.append(status)
    total_row = db.query_one(f"SELECT COUNT(*) AS n FROM tasks {where}", params)
    total = int(total_row["n"]) if total_row else 0
    params.extend([size, (page - 1) * size])
    rows = db.query(f"SELECT * FROM tasks {where} ORDER BY id DESC LIMIT ? OFFSET ?", params)
    return [_hydrate(r) for r in rows], total


def retry_task(task_id: int, workspace_id: str | None = None, actor: str = "api") -> dict:
    ws = workspace_id or workspace.current_workspace()
    task = get_task(task_id, ws)
    if not task:
        raise NotFound(f"任务不存在：{task_id}", "刷新任务列表确认 id；跨工作区的任务不能操作", code="E_TASK_NOT_FOUND")
    if task["status"] in {"running"}:
        raise BadRequest("任务正在执行，不能重置", "等它结束或重启服务后再重试", code="E_TASK_RUNNING")
    db.execute(
        "UPDATE tasks SET status = 'pending', attempts = 0, updated_at = ? WHERE id = ? AND workspace_id = ?",
        (db.now_iso(), int(task_id), ws),
    )
    events.emit("task.retried", "task", task_id, {"from_status": task["status"]}, actor=actor, workspace_id=ws)
    return get_task(task_id, ws) or {}


# ---------------------------------------------------------------- worker

def start_worker() -> dict:
    with _worker_lock:
        thread = _state.get("thread")
        if thread and thread.is_alive():
            return status()
        _stop_event.clear()
        interrupted = _mark_interrupted()
        thread = threading.Thread(target=_loop, name="workbench-worker", daemon=True)
        _state["thread"] = thread
        _state["started_at"] = db.now_iso()
        # 兼容旧 UI 字段名；v2 语义是“重启中断”，不再自动重排。
        _state["interrupted"] = interrupted
        _state["requeued"] = interrupted
        thread.start()
    return status()


def stop_worker(timeout: float = 3.0) -> None:
    _stop_event.set()
    thread = _state.get("thread")
    if thread and thread.is_alive():
        thread.join(timeout=timeout)


def _mark_interrupted() -> int:
    """上一次进程崩溃留下的 running 任务按 v2 口径标 interrupted，不自动重排。

    这是“事实优先”：服务不知道上次执行到哪一步，自动重跑可能重复写数据。
    要重跑由人或上游显式调用 retry_task。
    """
    rows = db.query("SELECT id, workspace_id, type, attempts FROM tasks WHERE status = 'running'")
    for row in rows:
        now = db.now_iso()
        db.execute(
            "UPDATE tasks SET status = 'interrupted', error = ?, finished_at = ?, updated_at = ? WHERE id = ?",
            ("服务重启：执行中断，需人工确认后重试", now, now, row["id"]),
        )
        events.emit(
            "task.interrupted", "task", row["id"],
            {"type": row["type"], "attempts": row["attempts"], "reason": "服务重启，执行状态未知"},
            actor="worker", workspace_id=row["workspace_id"],
        )
    return len(rows)


def _loop() -> None:
    while not _stop_event.is_set():
        try:
            task = _claim()
        except Exception as exc:  # 数据库短暂不可用不能让 worker 静默退出
            print(f"[worker] WARN 取任务失败：{exc}")
            _stop_event.wait(settings.WORKER_POLL_INTERVAL)
            continue
        if not task:
            _state["last_poll_at"] = db.now_iso()
            _stop_event.wait(settings.WORKER_POLL_INTERVAL)
            continue
        _process(task)


def _claim() -> dict | None:
    with db.tx() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE status = 'pending' ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE tasks SET status = 'running', started_at = ?, finished_at = NULL, attempts = attempts + 1, updated_at = ? WHERE id = ?",
            (db.now_iso(), db.now_iso(), row["id"]),
        )
    task = _hydrate(row)
    task["attempts"] = int(row["attempts"]) + 1
    task["status"] = "running"
    return task


def _process(task: dict) -> None:
    ws = task["workspace_id"]
    token = workspace.set_current_workspace(ws)
    task_id = task["id"]
    attempts = int(task["attempts"])
    try:
        events.emit(
            "task.started", "task", task_id,
            {"type": task["type"], "attempt": attempts, "max_attempts": settings.TASK_MAX_ATTEMPTS},
            actor="worker", workspace_id=ws,
        )
        handler = HANDLERS.get(task["type"])
        if handler is None:
            raise AppError(
                f"没有处理器：{task['type']}",
                "下游模块未注册该 handler；重启服务让模块完成注册",
                code="E_TASK_NO_HANDLER",
            )
        result = handler(task.get("payload") or {}) or {}
        now = db.now_iso()
        db.execute(
            "UPDATE tasks SET status = 'done', result_json = ?, error = NULL, finished_at = ?, updated_at = ? WHERE id = ?",
            (_dump(result), now, now, task_id),
        )
        _state["processed"] = int(_state.get("processed", 0)) + 1
        events.emit(
            "task.done", "task", task_id,
            {"type": task["type"], "attempt": attempts, "result_preview": _preview(result)},
            actor="worker", workspace_id=ws,
        )
    except Exception as exc:  # noqa: BLE001 - 处理器任何异常都要进状态机
        code = getattr(exc, "code", "E_TASK_HANDLER")
        message = getattr(exc, "message", str(exc))
        permanent = bool(getattr(exc, "extra", {}).get("permanent")) or code in {"E_TASK_NO_HANDLER"}
        trace = traceback.format_exc(limit=3)
        if permanent or attempts >= settings.TASK_MAX_ATTEMPTS:
            now = db.now_iso()
            db.execute(
                "UPDATE tasks SET status = 'failed', error = ?, finished_at = ?, updated_at = ? WHERE id = ?",
                (f"{code}: {message}", now, now, task_id),
            )
            _state["failed"] = int(_state.get("failed", 0)) + 1
            events.emit(
                "task.failed", "task", task_id,
                {"type": task["type"], "attempt": attempts, "code": code, "message": message,
                 "permanent": permanent, "trace": trace},
                actor="worker", workspace_id=ws,
            )
            print(f"[worker] 任务 {task_id} 最终失败：{code} {message}")
        else:
            db.execute(
                "UPDATE tasks SET status = 'pending', updated_at = ? WHERE id = ?",
                (db.now_iso(), task_id),
            )
            events.emit(
                "task.retry", "task", task_id,
                {"type": task["type"], "attempt": attempts, "next_attempt": attempts + 1,
                 "code": code, "message": message},
                actor="worker", workspace_id=ws,
            )
            _stop_event.wait(min(2 ** attempts, 8))
    finally:
        workspace.reset_workspace(token)


def status() -> dict:
    thread = _state.get("thread")
    counts = {}
    try:
        for row in db.query("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status"):
            counts[row["status"]] = int(row["n"])
    except Exception as exc:  # pragma: no cover
        counts = {"error": str(exc)}
    return {
        "ok": bool(thread and thread.is_alive()),
        "thread_alive": bool(thread and thread.is_alive()),
        "enabled": settings.WORKER_ENABLED,
        "started_at": _state.get("started_at"),
        "last_poll_at": _state.get("last_poll_at"),
        "processed": int(_state.get("processed", 0)),
        "failed": int(_state.get("failed", 0)),
        "requeued": int(_state.get("requeued", 0)),
        "interrupted": int(_state.get("interrupted", 0)),
        "interval_s": settings.WORKER_POLL_INTERVAL,
        "counts": counts,
        "handlers": len(HANDLERS),
    }


# ---------------------------------------------------------------- 内置演示处理器

def _echo(payload: dict) -> dict:
    """把 payload 原样返回，用于验证队列能否跑通（不含业务逻辑）。"""
    return {"echo": payload, "echoed_at": db.now_iso()}


def _boom(payload: dict) -> dict:
    """故意抛错，用于验证重试与 failed 状态。"""
    raise AppError(
        payload.get("message") or "演示用失败：故意抛错",
        "这是验收用例 core.boom，不是真故障",
        code="E_TASK_DEMO_FAIL",
    )


def register_default_handlers() -> None:
    register_handler("core.echo", _echo)
    register_handler("core.boom", _boom)


def _hydrate(row: dict | None) -> dict | None:
    if not row:
        return None
    item = dict(row)
    item["payload"] = _loads(item.pop("payload_json", None))
    item["result"] = _loads(item.pop("result_json", None))
    item["attempts"] = int(item.get("attempts") or 0)
    return item


def _dump(payload: Any) -> str:
    if payload is None:
        return "{}"
    if isinstance(payload, str):
        try:
            json.loads(payload)
            return payload
        except ValueError:
            return json.dumps({"text": payload}, ensure_ascii=False)
    return json.dumps(payload, ensure_ascii=False, default=str)


def _loads(text: str | None) -> dict:
    if not text:
        return {}
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {"value": value}
    except ValueError:
        return {"raw": text}


def _preview(result: dict, limit: int = 1500) -> str:
    try:
        text = json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(result)[:limit]
    return text[:limit]
