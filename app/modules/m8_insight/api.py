"""W11 经营与广告接口：/api/v1/m8/*，以及 09:00 日报调度线程。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request

from core import workspace
from core.errors import BadRequest
from modules.m0_core.exporter import write_csv
from modules.m8_insight import report

bp = Blueprint("m8_insight", __name__)

_scheduler_lock = threading.Lock()
_scheduler_thread: threading.Thread | None = None
_last_auto_date: str | None = None


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _ws() -> str:
    return workspace.resolve_workspace()


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'Content-Type: application/json，body 形如 {"date": "2026-11-22"}',
                         code="E_BODY")
    return data


def start_daily_scheduler(workspace_id: str | None = None) -> dict:
    """09:00 自动生成 T-1 日报；启动时先幂等回填最近 3 天。进程内单例。"""
    global _scheduler_thread, _last_auto_date
    with _scheduler_lock:
        if _scheduler_thread and _scheduler_thread.is_alive():
            return {"ok": True, "already_running": True}
        ws = workspace_id or workspace.current_workspace()

        def _loop() -> None:
            global _last_auto_date
            while True:
                try:
                    now = datetime.now().astimezone()
                    yesterday = (now.date() - timedelta(days=1)).isoformat()
                    if now.hour >= 9 and _last_auto_date != yesterday:
                        report.generate_daily_report(ws, yesterday, actor="scheduler")
                        _last_auto_date = yesterday
                except Exception as exc:  # noqa: BLE001 - 调度不许把服务拖死
                    print(f"[m8] 日报调度失败：{exc}")
                time.sleep(60)

        _scheduler_thread = threading.Thread(target=_loop, name="m8-daily-report", daemon=True)
        _scheduler_thread.start()
        try:
            report.ensure_reports(ws, 3, actor="startup")
        except Exception as exc:  # noqa: BLE001
            print(f"[m8] 启动回填日报失败：{exc}")
        return {"ok": True, "started": True, "thread_alive": _scheduler_thread.is_alive()}


@bp.get("/api/v1/m8/status")
def status():
    ws = _ws()
    return ok(report.status(ws), {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m8/seed_demo")
def seed_demo():
    ws = _ws()
    return ok(report.seed_demo(ws, actor="api"), {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m8/metrics_sync")
def metrics_sync():
    ws = _ws()
    body = _body()
    return ok(report.sync_metrics(ws, body.get("date"), actor="api"), {"workspace_id": ws})


@bp.get("/api/v1/m8/metrics")
def metrics():
    ws = _ws()
    rows = report.list_metrics(ws, request.args.get("date_from"), request.args.get("date_to"))
    return ok(rows, {"workspace_id": ws, "count": len(rows)})


@bp.get("/api/v1/m8/reports")
def reports():
    ws = _ws()
    return ok(report.list_reports(ws), {"workspace_id": ws})


@bp.get("/api/v1/m8/daily_report")
def daily_report():
    ws = _ws()
    return ok(report.get_report(ws, request.args.get("date")), {"workspace_id": ws})


@bp.post("/api/v1/m8/report_generate")
def report_generate():
    ws = _ws()
    body = _body()
    if body.get("days"):
        return ok(report.ensure_reports(ws, int(body["days"]), actor="api"), {"workspace_id": ws})
    return ok(report.generate_daily_report(ws, body.get("date"), actor="api"), {"workspace_id": ws})


@bp.get("/api/v1/m8/diagnostics")
def diagnostics():
    ws = _ws()
    return ok(report.diagnostics(ws, request.args.get("date")), {"workspace_id": ws})


@bp.get("/api/v1/m8/diagnostic_trace")
def diagnostic_trace():
    ws = _ws()
    return ok(report.trace_diagnostic(ws, request.args.get("date"), request.args.get("id")),
              {"workspace_id": ws})


@bp.get("/api/v1/m8/export")
def export():
    ws = _ws()
    kind = (request.args.get("kind") or "metrics").strip()
    if kind == "report":
        data = report.get_report(ws, request.args.get("date"))
        rows = []
        for key, value in (data.get("kpis") or {}).items():
            rows.append({"section": "KPI", "item": key, "value": value, "basis": ""})
        for anomaly in data.get("anomalies") or []:
            basis = anomaly.get("metric_basis") or {}
            rows.append({"section": "异常", "item": anomaly.get("title"), "value": anomaly.get("message"),
                         "basis": f"{basis.get('metric')} 当前 {basis.get('current')} / 基线 {basis.get('baseline')} / 变化 {basis.get('delta_pct')}"})
        for action in data.get("today_top3") or []:
            basis = action.get("metric_basis") or {}
            rows.append({"section": "今日三件", "item": action.get("action"), "value": action.get("why"),
                         "basis": f"{basis.get('metric')} 当前 {basis.get('current')} / 基线 {basis.get('baseline')} / 变化 {basis.get('delta_pct')}"})
        rows.append({"section": "GMV Max", "item": "口径", "value": (data.get("gmv_max") or {}).get("label"),
                     "basis": (data.get("gmv_max") or {}).get("note")})
        columns = [("分区", "section"), ("条目", "item"), ("内容", "value"), ("指标依据", "basis")]
        info = write_csv("W11_经营日报", columns, rows)
    else:
        rows = report.list_metrics(ws, request.args.get("date_from"), request.args.get("date_to"))
        columns = [("日期", "date"), ("商品", "product_title"), ("曝光", "views"), ("订单", "orders"),
                   ("GMV", "gmv"), ("广告花费", "ad_spend"), ("归因GMV(含自然单)", "ad_gmv"),
                   ("退款", "refunds"), ("来源", "source"), ("抓取时间", "fetched_at")]
        info = write_csv("W11_指标明细", columns, rows)
    return ok(info, {"workspace_id": ws, "gmv_max_label": report.GMV_MAX_LABEL})
