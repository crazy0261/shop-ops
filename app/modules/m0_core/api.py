"""W1/W2 的系统接口：/health、事件、任务、模型调试、闸门调试、CSV 导出。

接口一律 /api/v1/m0/<action>，成功 {ok,data,meta}，失败 {ok:false,error}。
m0 = 底座域（modules/m0_core），业务域仍是 m1..m8。
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request, send_file

from config import effective_config, settings
from core import db, events, guard, llm, workspace
from core.errors import AppError, BadRequest, NotFound
from core.workspace import WS_ID_RE
from modules.m0_core import queue
from modules.m0_core.exporter import ExportError, resolve_export, write_csv

bp = Blueprint("m0_core", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _page() -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(500, int(request.args.get("size", 50))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("分页参数必须是整数", "?page=1&size=50", code="E_PAGE") from exc
    return page, size


def _body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        raise BadRequest("请求体必须是 JSON", 'Content-Type: application/json，body 形如 {"type":"core.echo"}')
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", "把参数放进一个 {} 里")
    return data


# ---------------------------------------------------------------- 健康与状态

def health_snapshot() -> dict:
    db_info: dict
    try:
        row = db.query_one("SELECT 1 AS one")
        counts = db.table_counts()
        size_mb = round(settings.DB_PATH.stat().st_size / 1024 / 1024, 2) if settings.DB_PATH.exists() else 0
        db_info = {
            "ok": bool(row and row.get("one") == 1),
            "path": str(settings.DB_PATH),
            "wal": True,
            "size_mb": size_mb,
            "tables": len(counts),
            "rows": counts,
        }
    except Exception as exc:  # noqa: BLE001
        db_info = {"ok": False, "path": str(settings.DB_PATH), "error": str(exc)}

    worker_info = queue.status()
    llm_info = llm.health()
    ok_flag = bool(db_info.get("ok")) and bool(worker_info.get("thread_alive")) and bool(llm_info.get("ok"))
    return {
        "ok": ok_flag,
        "db": db_info,
        "worker": worker_info,
        "llm": llm_info,
        "version": settings.VERSION,
    }


@bp.get("/api/v1/m0/system_status")
def system_status():
    snap = health_snapshot()
    snap["config"] = effective_config()
    snap["workspaces"] = workspace.list_workspaces()
    snap["guard_kinds"] = guard.describe()
    snap["next_step"] = "演示模式可直接点「模型台」跑 15 种 task_type；有 Key 后在 .env 填 ARK_MODEL_* 并重启"
    return ok(snap)


@bp.get("/api/v1/m0/config")
def config_view():
    return ok(effective_config(), {"masked": True})


# ---------------------------------------------------------------- 事件

@bp.get("/api/v1/m0/events")
def list_events_api():
    page, size = _page()
    prefix = request.args.get("type") or None
    ws = workspace.current_workspace()
    rows = events.list_events(limit=size, offset=(page - 1) * size, type_prefix=prefix, workspace_id=ws)
    total = events.count_events(type_prefix=prefix, workspace_id=ws)
    return ok(rows, {"total": total, "page": page, "size": size})


# ---------------------------------------------------------------- 任务

@bp.get("/api/v1/m0/tasks")
def list_tasks_api():
    page, size = _page()
    status = request.args.get("status") or None
    if status and status not in {"pending", "running", "done", "failed"}:
        raise BadRequest(f"状态只能是 pending/running/done/failed：{status}", "不传即全部", code="E_TASK_STATUS")
    rows, total = queue.list_tasks(status=status, page=page, size=size)
    return ok(rows, {"total": total, "page": page, "size": size})


@bp.get("/api/v1/m0/task_types")
def task_types_api():
    return ok({"handlers": queue.handler_table(), "counts": queue.status().get("counts", {})})


@bp.post("/api/v1/m0/task_create")
def task_create():
    body = _body()
    task_type = body.get("type")
    if not task_type:
        raise BadRequest("缺少 type", "body 形如 {\"type\":\"core.echo\",\"payload\":{...}}")
    task = queue.enqueue(task_type, body.get("payload"), actor="api")
    events.emit("task.api_create", "task", task["id"], {"type": task_type}, actor="api",
                workspace_id=task["workspace_id"])
    return ok(task, {"next": f"/api/v1/m0/tasks?status=pending"})


@bp.post("/api/v1/m0/task_retry")
def task_retry():
    body = _body()
    task_id = body.get("id")
    if not task_id:
        raise BadRequest("缺少 id", "body 形如 {\"id\":12}")
    task = queue.retry_task(int(task_id), actor="api")
    return ok(task)


@bp.post("/api/v1/m0/workspace_ensure")
def workspace_ensure():
    body = _body()
    ws_id = str(body.get("id") or "").strip()
    if not WS_ID_RE.match(ws_id):
        raise BadRequest(f"工作区 id 不合法：{ws_id}", "字母/数字/下划线/短横线，最长 40 字符")
    row = workspace.ensure_workspace(ws_id, body.get("name") or "", bool(body.get("is_test", True)))
    events.emit("workspace.ensured", "workspace", ws_id, {"name": row.get("name")}, actor="api", workspace_id=ws_id)
    return ok(row)


@bp.get("/api/v1/m0/workspaces")
def workspaces_api():
    return ok(workspace.list_workspaces())


# ---------------------------------------------------------------- 模型网关

@bp.get("/api/v1/m0/llm_task_types")
def llm_task_types():
    return ok({"task_types": llm.task_types_meta(), "health": llm.health()})


@bp.post("/api/v1/m0/llm_run")
def llm_run_api():
    body = _body()
    task_type = body.get("task_type") or body.get("type")
    if not task_type:
        raise BadRequest("缺少 task_type", "body 形如 {\"task_type\":\"text.copy\",\"payload\":{\"text\":\"...\"}}")
    payload = body.get("payload")
    result = llm.run(task_type, payload, actor="api")
    return ok(result, {"mock": result.get("mock"), "latency_ms": result.get("latency_ms")})


@bp.get("/api/v1/m0/llm_calls")
def llm_calls_api():
    page, size = _page()
    ws = workspace.current_workspace()
    total_row = db.query_one("SELECT COUNT(*) AS n FROM llm_calls WHERE workspace_id = ?", (ws,))
    total = int(total_row["n"]) if total_row else 0
    rows = db.query(
        "SELECT id, task_type, model, input_tokens, output_tokens, latency_ms, ok, created_at "
        "FROM llm_calls WHERE workspace_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
        (ws, size, (page - 1) * size),
    )
    return ok(rows, {"total": total, "page": page, "size": size})


@bp.get("/api/v1/m0/llm_failures")
def llm_failures_api():
    return ok(llm.failure_state())


# ---------------------------------------------------------------- 合规闸门

@bp.get("/api/v1/m0/guard_kinds")
def guard_kinds():
    return ok(guard.describe())


@bp.post("/api/v1/m0/guard_check")
def guard_check():
    body = _body()
    kind = body.get("kind")
    if not kind:
        raise BadRequest("缺少 kind", "只能是 " + " / ".join(guard.KINDS))
    result = guard.check(kind, body.get("payload"))
    if not result["pass"]:
        events.emit(
            "guard.blocked", "guard", kind,
            {"kind": kind, "codes": [v["code"] for v in result["violations"]]},
            actor="api",
        )
    return ok(result)


# ---------------------------------------------------------------- CSV 导出

EXPORT_SPECS = {
    "events": (
        [("事件ID", "id"), ("时间", "created_at"), ("工作区", "workspace_id"), ("类型", "type"),
         ("对象类型", "ref_type"), ("对象ID", "ref_id"), ("操作者", "actor"), ("载荷", "payload_json")],
        "SELECT id, created_at, workspace_id, type, ref_type, ref_id, actor, payload_json FROM events "
        "WHERE workspace_id = ? ORDER BY id DESC LIMIT 20000",
        "事件日志",
    ),
    "tasks": (
        [("任务ID", "id"), ("类型", "type"), ("状态", "status"), ("尝试次数", "attempts"),
         ("创建时间", "created_at"), ("更新时间", "updated_at"), ("载荷", "payload_json")],
        "SELECT id, type, status, attempts, created_at, updated_at, payload_json FROM tasks "
        "WHERE workspace_id = ? ORDER BY id DESC LIMIT 20000",
        "任务清单",
    ),
    "llm_calls": (
        [("调用ID", "id"), ("时间", "created_at"), ("task_type", "task_type"), ("模型", "model"),
         ("输入tokens", "input_tokens"), ("输出tokens", "output_tokens"), ("耗时ms", "latency_ms"), ("成功", "ok")],
        "SELECT id, created_at, task_type, model, input_tokens, output_tokens, latency_ms, ok FROM llm_calls "
        "WHERE workspace_id = ? ORDER BY id DESC LIMIT 20000",
        "模型调用账单",
    ),
}


@bp.get("/api/v1/m0/export_csv")
def export_csv():
    kind = request.args.get("kind") or "events"
    spec = EXPORT_SPECS.get(kind)
    if not spec:
        raise NotFound(f"不支持的导出类型：{kind}", "可选：" + " / ".join(EXPORT_SPECS))
    columns, sql, label = spec
    ws = workspace.current_workspace()
    rows = db.query(sql, (ws,))
    try:
        info = write_csv(f"{label}_{ws}", columns, rows)
    except ExportError as exc:
        raise BadRequest(str(exc), "确认 exports/ 目录可写") from exc
    events.emit("export.csv", "export", info["name"], {"kind": kind, "rows": info["rows"]}, actor="api", workspace_id=ws)
    return ok(info, {"kind": kind})


@bp.get("/api/v1/m0/download")
def download():
    name = request.args.get("name") or ""
    try:
        path = resolve_export(name)
    except ExportError as exc:
        raise NotFound(str(exc), "从导出返回的 url 直接下载，不要手拼文件名") from exc
    return send_file(path, as_attachment=True, download_name=path.name, mimetype="text/csv")


# ---------------------------------------------------------------- 蓝图级错误兜底

@bp.errorhandler(AppError)
def handle_app_error(exc: AppError):
    return jsonify(exc.payload()), exc.http_status
