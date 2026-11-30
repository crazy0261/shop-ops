"""W9 发布台接口：/api/v1/m6/*。

成功 {ok,data,meta}；失败 {ok:false,error}。所有写操作落 events（在 engine 内）。
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request, send_file

from core import db, workspace
from core.errors import BadRequest
from modules.m0_core.exporter import write_csv
from modules.m6_publish import engine

bp = Blueprint("m6_publish", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _ws() -> str:
    return workspace.resolve_workspace()


def _page() -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(500, int(request.args.get("size", 50))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("分页参数必须是整数", "?page=1&size=50", code="E_PAGE") from exc
    return page, size


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'Content-Type: application/json，body 形如 {"job_id": 1}',
                         code="E_BODY")
    return data


@bp.get("/api/v1/m6/status")
def status():
    ws = _ws()
    return ok(engine.status_snapshot(ws), {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m6/seed_demo")
def seed_demo():
    ws = _ws()
    return ok(engine.seed_demo(ws, actor="api"), {"workspace_id": ws, "mode": "sandbox"})


@bp.get("/api/v1/m6/calendar")
def calendar():
    ws = _ws()
    start = request.args.get("start")
    try:
        days = int(request.args.get("days", 7))
    except (TypeError, ValueError) as exc:
        raise BadRequest("days 必须是整数", "?start=2026-11-17&days=7", code="E_PAGE") from exc
    return ok(engine.calendar(ws, start, days), {"workspace_id": ws})


@bp.get("/api/v1/m6/jobs")
def jobs():
    ws = _ws()
    page, size = _page()
    rows, total = engine.list_jobs(ws, request.args.get("status"), page, size)
    return ok(rows, {"total": total, "page": page, "size": size, "workspace_id": ws})


@bp.post("/api/v1/m6/job_create")
def job_create():
    ws = _ws()
    return ok(engine.create_job(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m6/job_precheck")
def job_precheck():
    ws = _ws()
    body = _body()
    if not body.get("job_id"):
        raise BadRequest("缺少 job_id", "从发布单列表取 id", code="E_PUB_JOB_ID")
    return ok(engine.precheck_job(ws, int(body["job_id"]), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m6/job_publish")
def job_publish():
    ws = _ws()
    body = _body()
    if not body.get("job_id"):
        raise BadRequest("缺少 job_id", "从发布单列表取 id", code="E_PUB_JOB_ID")
    result = engine.publish_job(
        ws, int(body["job_id"]), confirm=bool(body.get("confirm")),
        simulate_error=body.get("simulate_error"), platform_code=body.get("platform_code"), actor="api",
    )
    return ok(result, {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m6/job_retry")
def job_retry():
    ws = _ws()
    body = _body()
    if not body.get("job_id"):
        raise BadRequest("缺少 job_id", "从失败发布单取 id", code="E_PUB_JOB_ID")
    return ok(engine.retry_job(ws, int(body["job_id"]), confirm=bool(body.get("confirm")),
                               actor="api", force=bool(body.get("force"))), {"workspace_id": ws})


@bp.post("/api/v1/m6/browser_mark_done")
def browser_mark_done():
    ws = _ws()
    body = _body()
    if not body.get("job_id"):
        raise BadRequest("缺少 job_id", "从等待人工的发布单取 id", code="E_PUB_JOB_ID")
    if not body.get("platform_ref"):
        raise BadRequest("缺少 platform_ref", "从浏览器发布成功页复制帖子 ID", code="E_PUB_NO_PLATFORM_REF")
    return ok(engine.mark_browser_done(ws, int(body["job_id"]), str(body["platform_ref"]),
                                      body.get("screenshot_path"), actor="human"),
              {"workspace_id": ws})


@bp.get("/api/v1/m6/quota")
def quota():
    ws = _ws()
    return ok(engine.quota_snapshot(ws, request.args.get("date")), {"workspace_id": ws})


@bp.get("/api/v1/m6/errors")
def errors():
    return ok(engine.errors_dictionary(), {"source": "2E_发布与经营.md"})


@bp.get("/api/v1/m6/evidence")
def evidence():
    ws = _ws()
    try:
        job_id = int(request.args.get("job_id", 0))
    except (TypeError, ValueError) as exc:
        raise BadRequest("job_id 必须是整数", "?job_id=1", code="E_PUB_JOB_ID") from exc
    path, _data = engine.evidence_for_job(ws, job_id)
    return send_file(str(path), as_attachment=False, download_name=path.name)


@bp.post("/api/v1/m6/simulate_7day")
def simulate_7day():
    ws = _ws()
    body = _body()
    result = engine.simulate_7day(ws, confirm=bool(body.get("confirm")), actor="api")
    return ok(result, {"workspace_id": ws, "mode": "sandbox"})


@bp.get("/api/v1/m6/export")
def export():
    ws = _ws()
    kind = (request.args.get("kind") or "jobs").strip()
    if kind == "calendar":
        data = engine.calendar(ws, request.args.get("start"), int(request.args.get("days", 7)))
        rows = []
        for day in data["days"]:
            for job in day["jobs"]:
                rows.append({
                    "date": day["date"], "job_id": job["id"], "account": job.get("account_handle"),
                    "content_type": job["content_type"], "ref_id": job["ref_id"],
                    "status": job["status"], "platform_ref": job.get("platform_ref"),
                    "evidence": job.get("evidence_path") or "",
                })
        columns = [("日期", "date"), ("发布单", "job_id"), ("账号", "account"), ("内容类型", "content_type"),
                   ("内容ID", "ref_id"), ("状态", "status"), ("平台回执", "platform_ref"), ("证据", "evidence")]
        info = write_csv("W9_发布日历", columns, rows)
    else:
        rows, _total = engine.list_jobs(ws, None, 1, 500)
        columns = [("发布单", "id"), ("计划时间", "scheduled_at"), ("账号", "account_handle"),
                   ("渠道", "channel"), ("内容类型", "content_type"), ("内容ID", "ref_id"),
                   ("状态", "status"), ("平台回执", "platform_ref"), ("错误码", "error_code"),
                   ("尝试", "attempts"), ("隐私", "privacy_level"), ("证据", "evidence_path")]
        info = write_csv("W9_发布单清单", columns, rows)
    return ok(info, {"workspace_id": ws})


@bp.get("/api/v1/m6/accounts")
def accounts():
    ws = _ws()
    rows = db.query(
        "SELECT id, handle, env_profile, status, is_test FROM accounts WHERE workspace_id = ? ORDER BY id", (ws,)
    )
    return ok(rows, {"workspace_id": ws})
