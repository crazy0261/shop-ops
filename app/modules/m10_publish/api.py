"""P5 发布计划接口：/api/v1/m7/*（plans/accounts/quota/calendar/evidence）。

旧 `/api/v1/m7/status` 属于资金台账；本模块用 `/api/v1/m7/publish_status` 避免抢路由。
"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from core import workspace
from core.errors import BadRequest
from modules.m0_core.exporter import write_csv
from modules.m10_publish import plans, schema

bp = Blueprint("m10_publish", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _ws() -> str:
    return workspace.resolve_workspace()


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'Content-Type: application/json', code="E_M10_BODY")
    return data


def _page() -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(200, int(request.args.get("size", 50))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("分页参数必须是整数", "?page=1&size=50", code="E_M10_PAGE") from exc
    return page, size


@bp.before_request
def _before():
    schema.ensure()


@bp.get("/api/v1/m7/publish_status")
def publish_status():
    ws = _ws()
    return ok(plans.status(ws), {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m7/plans_seed_demo")
def seed_demo():
    ws = _ws()
    return ok(plans.seed_demo(ws, actor="api"), {"workspace_id": ws, "mode": "sandbox"})


@bp.get("/api/v1/m7/accounts")
def accounts():
    ws = _ws()
    rows = plans.db.query(
        "SELECT id, platform, handle, label, env_profile, timezone, daily_limit, status, content_types, notes, is_test "
        "FROM accounts WHERE workspace_id=? AND platform IN ('tiktok','instagram') ORDER BY platform,id", (ws,)
    )
    return ok(rows, {"workspace_id": ws, "total": len(rows)})


@bp.get("/api/v1/m7/plans")
def plan_list():
    ws = _ws()
    page, size = _page()
    rows, total = plans.list_plans(ws, request.args.get("platform"), request.args.get("status"), page, size)
    return ok(rows, {"workspace_id": ws, "total": total, "page": page, "size": size})


@bp.get("/api/v1/m7/plan")
def plan_one():
    ws = _ws()
    pid = request.args.get("id", type=int)
    if not pid:
        raise BadRequest("缺少 id", "?id=publish_plans.id", code="E_PLAN_ID")
    return ok(plans.get_plan(ws, pid), {"workspace_id": ws})


@bp.post("/api/v1/m7/plan_create")
def plan_create():
    ws = _ws()
    return ok(plans.create_plan(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m7/plan_update")
def plan_update():
    ws = _ws()
    body = _body()
    pid = int(body.get("plan_id") or 0)
    if not pid:
        raise BadRequest("缺少 plan_id", "从计划列表取", code="E_PLAN_ID")
    plan = plans.get_plan(ws, pid)
    return ok(plans.update_plan(ws, plan, body, actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m7/plan_preflight")
def plan_preflight():
    ws = _ws()
    body = _body()
    pid = int(body.get("plan_id") or 0)
    if not pid:
        raise BadRequest("缺少 plan_id", "从计划列表取", code="E_PLAN_ID")
    return ok(plans.preflight(ws, plans.get_plan(ws, pid), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m7/plan_prepare")
def plan_prepare():
    ws = _ws()
    body = _body()
    pid = int(body.get("plan_id") or 0)
    if not pid:
        raise BadRequest("缺少 plan_id", "从计划列表取", code="E_PLAN_ID")
    return ok(plans.prepare(ws, plans.get_plan(ws, pid), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m7/plan_publish")
def plan_publish():
    ws = _ws()
    body = _body()
    pid = int(body.get("plan_id") or 0)
    if not pid:
        raise BadRequest("缺少 plan_id", "从计划列表取", code="E_PLAN_ID")
    plan = plans.get_plan(ws, pid)
    return ok(plans.publish(
        ws, plan, confirm=bool(body.get("confirm")), channel=str(body.get("channel") or "api"),
        simulate=body.get("simulate", True) is not False, actor="api",
    ), {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m7/browser_mark_done")
def browser_mark_done():
    ws = _ws()
    body = _body()
    pid = int(body.get("plan_id") or 0)
    if not pid:
        raise BadRequest("缺少 plan_id", "从发布计划取", code="E_PLAN_ID")
    return ok(plans.browser_mark_done(
        ws, plans.get_plan(ws, pid), str(body.get("post_url") or ""), body.get("screenshot"), actor="api",
    ), {"workspace_id": ws})


@bp.get("/api/v1/m7/calendar")
def calendar():
    ws = _ws()
    start = request.args.get("start")
    try:
        days = max(1, min(31, int(request.args.get("days", 7))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("days 必须是整数", "?start=2026-11-17&days=7", code="E_PAGE") from exc
    return ok(plans.calendar(ws, start, days), {"workspace_id": ws})


@bp.get("/api/v1/m7/quota")
def quota():
    ws = _ws()
    return ok(plans.quota_snapshot(ws, request.args.get("day")), {"workspace_id": ws})


@bp.get("/api/v1/m7/errors")
def errors():
    ws = _ws()
    failed = plans.db.query(
        "SELECT id, plan_no, platform, account_handle, status, remote_status, preflight_json, updated_at "
        "FROM publish_plans WHERE workspace_id=? AND (status='failed' OR remote_status IN ('verification_needed','rejected')) "
        "ORDER BY updated_at DESC LIMIT 50", (ws,)
    )
    for row in failed:
        row["preflight"] = plans._json(row.get("preflight_json"), {})
    return ok({"dictionary": {
        "E_PUB_QUOTA": "换账号 / 推到次日 / 降频",
        "E_PUB_CONFLICT": "换时段 / 换账号",
        "E_PUB_NEEDS_CONFIRM": "人工确认后再发",
        "E_PREFLIGHT": "按 12 项 fix 修",
        "E_PUB_SANDBOX_ONLY": "真实发布需凭证与平台审核",
    }, "failed_plans": failed}, {"workspace_id": ws})


@bp.get("/api/v1/m7/evidence")
def evidence():
    ws = _ws()
    pid = request.args.get("plan_id", type=int)
    if not pid:
        raise BadRequest("缺少 plan_id", "?plan_id=1", code="E_PLAN_ID")
    plan = plans.get_plan(ws, pid)
    path = plan.get("evidence") or {}
    return ok({"plan": plan, "evidence": plan.get("evidence"), "path": plan.get("evidence_path") or path.get("path")},
              {"workspace_id": ws})


@bp.get("/api/v1/m7/plans_export")
def export():
    ws = _ws()
    platform = request.args.get("platform")
    rows, _ = plans.list_plans(ws, platform, None, 1, 500)
    data = [{
        "plan_no": r.get("plan_no"), "platform": r.get("platform"), "account_handle": r.get("account_handle"),
        "content_type": r.get("content_type"), "status": r.get("status"), "remote_status": r.get("remote_status"),
        "scheduled_at": r.get("scheduled_at"), "published_at": r.get("published_at"),
        "platform_ref": r.get("platform_ref"), "version": r.get("version"),
        "media_hash": r.get("media_hash"), "product_id": r.get("product_id"),
    } for r in rows]
    path = write_csv("publish_plans", data, list(data[0].keys()) if data else ["plan_no"])
    return send_file(path, as_attachment=True, download_name=Path(path).name)
