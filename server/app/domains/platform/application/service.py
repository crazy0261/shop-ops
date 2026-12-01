"""B9 平台用例：模型网关、调用记录、连接器、健康与版本。"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.domains.platform.domain import rules
from app.domains.platform.infrastructure import repo

ROOT = Path(__file__).resolve().parents[4]
DATA_DIR = ROOT / "data"
CONNECTOR_CAPABILITIES = {
    "ali1688": ["product_search", "product_detail", "favorites"],
    "daren": ["snapshot_import", "cover_download"],
    "designkit": ["design_task", "export_pptx"],
    "model": ["text", "vision", "image", "video", "audio"],
}
AUTH_ERROR_HINTS = ("401", "鉴权", "未授权", "auth", "token")


class PlatformNotFound(LookupError):
    pass


class PlatformBadRequest(ValueError):
    pass


class PlatformConflict(RuntimeError):
    pass


Transport = Callable[[str, str], str]


def model_key_present() -> bool:
    return bool(os.environ.get("SHOPOPS_MODEL_KEY") or os.environ.get("ARK_API_KEY"))


def primary_model() -> str:
    return os.environ.get("SHOPOPS_MODEL_PRIMARY", "ark-text-primary")


def fallback_model() -> str:
    return os.environ.get("SHOPOPS_MODEL_FALLBACK", "ark-text-fallback")


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _mock_output(capability: str, prompt: str) -> str:
    return f"[mock] {capability}：结构一致但非真实调用（{rules.summarize(prompt, 40)}）"


def _default_transport(model: str, prompt: str) -> str:
    raise ConnectionError(f"模型通道未接入：{model}")


def _record(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID | None,
    capability: str,
    model: str,
    is_primary: bool,
    switch_reason: str | None,
    prompt: str,
    output: str | None,
    status: str,
    latency_ms: int | None,
    cost_cents: int = 0,
) -> uuid.UUID:
    return repo.insert_call(
        conn,
        store_id=store_id,
        capability=capability,
        model=model,
        vendor=None,
        is_primary=is_primary,
        switch_reason=switch_reason,
        request_digest=rules.digest(prompt),
        response_digest=None if output is None else rules.digest(output),
        status=status,
        latency_ms=latency_ms,
        cost_cents=cost_cents,
        request_summary=rules.summarize(prompt, 120),
        response_summary=None if output is None else rules.summarize(output, 120),
    )


def call_model(
    conn: psycopg.Connection,
    *,
    capability: str,
    prompt: str,
    store_id: uuid.UUID | None = None,
    transport: Transport | None = None,
) -> dict:
    """R-02/R-03：主备切换只在报错/限流/超时；无密钥只出 mock。"""
    try:
        rules.require_capability(capability)
    except rules.PlatformError as exc:
        raise PlatformBadRequest(str(exc)) from exc
    if not model_key_present():
        output = _mock_output(capability, prompt)
        call_id = _record(
            conn,
            store_id=store_id,
            capability=capability,
            model="mock",
            is_primary=True,
            switch_reason=None,
            prompt=prompt,
            output=output,
            status="mock",
            latency_ms=0,
        )
        return {
            "call_id": str(call_id),
            "status": "mock",
            "model": "mock",
            "switched": False,
            "output": output,
            "cost_cents": 0,
            "simulated": True,
            "note": "未配置模型密钥：结构与真实一致，但不是真实调用",
        }

    primary = primary_model()
    backup = fallback_model()
    runner = transport or _default_transport
    started = time.monotonic()
    try:
        output = runner(primary, prompt)
        latency = int((time.monotonic() - started) * 1000)
        call_id = _record(
            conn, store_id=store_id, capability=capability, model=primary,
            is_primary=True, switch_reason=None, prompt=prompt, output=output,
            status="success", latency_ms=latency,
        )
        return {"call_id": str(call_id), "status": "success", "model": primary,
                "switched": False, "output": output, "cost_cents": 0, "simulated": False}
    except Exception as primary_exc:  # noqa: BLE001 - 所有异常都要留痕
        reason = rules.switch_reason_for(primary_exc)
        if reason is None:
            latency = int((time.monotonic() - started) * 1000)
            call_id = _record(
                conn, store_id=store_id, capability=capability, model=primary,
                is_primary=True, switch_reason=None, prompt=prompt, output=None,
                status="failed", latency_ms=latency,
            )
            return {
                "call_id": str(call_id), "status": "failed", "model": primary,
                "switched": False, "error": f"{type(primary_exc).__name__}: {primary_exc}",
                "note": "业务性失败不切备用",
            }
        if not backup:
            latency = int((time.monotonic() - started) * 1000)
            call_id = _record(
                conn, store_id=store_id, capability=capability, model=primary,
                is_primary=True, switch_reason=None, prompt=prompt, output=None,
                status="failed", latency_ms=latency,
            )
            return {
                "call_id": str(call_id), "status": "failed", "model": primary,
                "switched": False,
                "error": f"主用{reason}：{primary_exc}；备用未配置",
            }
        try:
            output = runner(backup, prompt)
            latency = int((time.monotonic() - started) * 1000)
            call_id = _record(
                conn, store_id=store_id, capability=capability, model=backup,
                is_primary=False,
                switch_reason=f"{reason}：{type(primary_exc).__name__}",
                prompt=prompt, output=output, status="success", latency_ms=latency,
            )
            return {"call_id": str(call_id), "status": "success", "model": backup,
                    "switched": True, "switch_reason": reason, "output": output,
                    "cost_cents": 0, "simulated": False}
        except Exception as backup_exc:  # noqa: BLE001
            latency = int((time.monotonic() - started) * 1000)
            call_id = _record(
                conn, store_id=store_id, capability=capability, model=backup,
                is_primary=False,
                switch_reason=(
                    f"主用{reason}：{type(primary_exc).__name__}: {primary_exc}；"
                    f"备用失败：{type(backup_exc).__name__}: {backup_exc}"
                ),
                prompt=prompt, output=None, status="failed", latency_ms=latency,
            )
            failures = rules.consecutive_failures(
                repo.recent_statuses(conn, store_id=store_id, capability=capability)
            )
            if failures >= rules.MAX_CONSECUTIVE_FAILURES:
                repo.update_call_status(conn, call_id, "manual")
            return {
                "call_id": str(call_id),
                "status": "manual" if failures >= rules.MAX_CONSECUTIVE_FAILURES else "failed",
                "model": backup, "switched": True, "switch_reason": reason,
                "error": f"主备都失败：{primary_exc} / {backup_exc}",
                "consecutive_failures": failures,
            }


def _call_payload(row: Mapping) -> dict:
    return {
        "id": str(row["id"]),
        "store_id": None if row["store_id"] is None else str(row["store_id"]),
        "capability": row["capability"],
        "model": row["model"],
        "is_primary": row["is_primary"],
        "switch_reason": row["switch_reason"],
        "request_digest": row["request_digest"],
        "response_digest": row["response_digest"],
        "request_summary": row["request_summary"],
        "response_summary": row["response_summary"],
        "status": row["status"],
        "latency_ms": row["latency_ms"],
        "cost_cents": row["cost_cents"],
        "created_at": _iso(row["created_at"]),
        "mock": row["model"] == "mock" or row["status"] == "mock",
    }


def list_calls(
    conn: psycopg.Connection,
    *,
    store_id=None,
    capability: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    if not rules.allowed_page_size(page_size):
        raise PlatformBadRequest("每页只能是 50 / 100 / 200")
    if capability is not None:
        rules.require_capability(capability)
    store = None if store_id in (None, "") else uuid.UUID(str(store_id))
    rows = repo.list_calls(
        conn, store_id=store, capability=capability, status=status,
        limit=page_size, offset=(page - 1) * page_size,
    )
    total = repo.count_calls(conn, store_id=store, capability=capability, status=status)
    return {
        "items": [_call_payload(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def call_detail(conn: psycopg.Connection, call_id: uuid.UUID) -> dict:
    row = repo.get_call(conn, call_id)
    if row is None:
        raise PlatformNotFound("调用记录不存在")
    return _call_payload(row)


# --------------------------------------------------------------------------
# 连接器
# --------------------------------------------------------------------------
def _plugin_rows(conn: psycopg.Connection) -> dict[str, Mapping]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT p.*, (
                SELECT count(*) FROM cfg_credentials c
                WHERE c.holder_type = 'plugin' AND c.holder_id = p.id
            ) AS secret_count
            FROM cfg_plugins p
            """
        )
        return {row["kind"]: row for row in cur.fetchall()}


def sync_connectors(conn: psycopg.Connection) -> list[Mapping]:
    repo.ensure_connectors(conn)
    plugins = _plugin_rows(conn)
    for kind in ("ali1688", "daren", "designkit"):
        row = plugins.get(kind)
        configured = False
        auth_failed = False
        if row is not None:
            configured = bool(row["secret_count"]) or any(
                value not in (None, "") for value in (row["config"] or {}).values()
            )
            last = (row["last_test_result"] or "").lower()
            auth_failed = configured and any(hint in last for hint in AUTH_ERROR_HINTS)
        status = (
            "auth_failed"
            if auth_failed
            else "configured"
            if configured
            else "not_configured"
        )
        repo.upsert_connector(
            conn,
            kind=kind,
            status=status,
            capabilities=CONNECTOR_CAPABILITIES[kind],
            last_ok=False,
            last_error=None if not auth_failed else (row["last_test_result"] if row else None),
        )
    repo.upsert_connector(
        conn,
        kind="model",
        status="configured" if model_key_present() else "not_configured",
        capabilities=CONNECTOR_CAPABILITIES["model"],
        last_ok=False,
        last_error=None if model_key_present() else "未配置模型密钥，进入 mock",
    )
    return repo.list_connectors(conn)


def _connector_payload(row: Mapping) -> dict:
    labels = {
        "configured": "已配置",
        "not_configured": "未配置",
        "auth_failed": "已配置但鉴权失败",
    }
    return {
        "kind": row["kind"],
        "status": row["status"],
        "status_label": labels.get(row["status"], row["status"]),
        "capabilities": row["capabilities"],
        "last_ok_at": _iso(row["last_ok_at"]),
        "last_error": row["last_error"],
    }


def connectors(conn: psycopg.Connection) -> dict:
    rows = sync_connectors(conn)
    return {"items": [_connector_payload(row) for row in rows], "total": len(rows)}


def selftest(conn: psycopg.Connection, kind: str) -> dict:
    if kind not in rules.CONNECTOR_KINDS:
        raise PlatformNotFound("连接器不存在")
    sync_connectors(conn)
    row = repo.get_connector(conn, kind)
    assert row is not None
    if row["status"] == "not_configured":
        message = "平台错误原文：未配置凭据，请先到配置管理填写"
        status = "not_configured"
    else:
        message = "平台错误原文：本机未接入真实通道，自检不发起外部调用"
        status = "auth_failed"
    repo.upsert_connector(
        conn,
        kind=kind,
        status=status,
        capabilities=list(row["capabilities"] or []),
        last_ok=False,
        last_error=message,
    )
    return {"kind": kind, "status": status, "ok": False, "message": message}


# --------------------------------------------------------------------------
# 健康
# --------------------------------------------------------------------------
def _db_health(conn: psycopg.Connection) -> tuple[str, str]:
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            version = cur.fetchone()
            cur.execute("SELECT 1")
        return "ok", f"schema={version['version_num'] if version else '未知'}"
    except psycopg.Error as exc:
        return "unavailable", type(exc).__name__


def _disk_health() -> tuple[str, str]:
    DATA_DIR.mkdir(exist_ok=True)
    probe = DATA_DIR / ".health"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return "ok", str(DATA_DIR)
    except OSError as exc:
        return "unwritable", type(exc).__name__


def _queue_health(conn: psycopg.Connection) -> tuple[str, str]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT count(*) AS pending,
                   max(now() - created_at) AS oldest
            FROM core_tasks WHERE status = 'pending'
            """
        )
        row = cur.fetchone()
    pending = int(row["pending"])
    oldest = row["oldest"]
    minutes = 0 if oldest is None else int(oldest.total_seconds() // 60)
    if pending == 0:
        return "ok", "积压 0 条"
    value = "backlog" if minutes >= 30 else "ok"
    return value, f"积压 {pending} 条 / 最老 {minutes} 分钟"


def _external_health(conn: psycopg.Connection) -> tuple[str, str]:
    rows = sync_connectors(conn)
    statuses = [row["status"] for row in rows if row["kind"] != "model"]
    if "auth_failed" in statuses:
        return "auth_failed", "有连接器鉴权失败"
    if all(status == "configured" for status in statuses):
        return "ok", "三条插件均已配置"
    return "not_configured", "有连接器未配置"


def capture_health(conn: psycopg.Connection) -> dict:
    db_value, db_detail = _db_health(conn)
    disk_value, disk_detail = _disk_health()
    queue_value, queue_detail = _queue_health(conn)
    external_value, external_detail = _external_health(conn)
    model_value = "ok" if model_key_present() else "mock"
    model_detail = "真实密钥已配置" if model_key_present() else "未配置密钥，只出 mock"
    for dimension, value, detail in (
        ("db", db_value, db_detail),
        ("disk", disk_value, disk_detail),
        ("queue", queue_value, queue_detail),
        ("external", external_value, external_detail),
        ("model", model_value, model_detail),
    ):
        repo.insert_health(conn, dimension=dimension, value=value, detail=detail)
    return {"captured": 5, "dimensions": [d for d, _, _ in (
        ("db", db_value, db_detail),
        ("disk", disk_value, disk_detail),
        ("queue", queue_value, queue_detail),
        ("external", external_value, external_detail),
        ("model", model_value, model_detail),
    )]}


def capture_health_if_due(conn: psycopg.Connection, minutes: int = 5) -> bool:
    last = repo.last_capture(conn)
    if last is not None and (datetime.now(timezone.utc) - last) < timedelta(minutes=minutes):
        return False
    capture_health(conn)
    return True


def health(conn: psycopg.Connection) -> dict:
    latest = repo.latest_health(conn)
    recent = repo.recent_health(conn, 200)
    if not latest:
        return {
            "items": [],
            "note": "还没有健康快照；调度器会定时采集，不在打开页面时采集",
            "captured_at": None,
        }
    items = []
    for dimension in rules.HEALTH_DIMENSIONS:
        row = next((item for item in latest if item["dimension"] == dimension), None)
        anomaly = rules.anomaly_run(recent, dimension)
        items.append(
            {
                "dimension": dimension,
                "value": None if row is None else row["value"],
                "detail": None if row is None else row["detail"],
                "captured_at": None if row is None else _iso(row["captured_at"]),
                "anomaly": anomaly,
            }
        )
    captured = max((row["captured_at"] for row in latest), default=None)
    return {"items": items, "captured_at": _iso(captured)}


# --------------------------------------------------------------------------
# 版本
# --------------------------------------------------------------------------
def versions(conn: psycopg.Connection) -> dict:
    repo.ensure_versions(conn)
    rows = repo.list_versions(conn)
    return {
        "items": [
            {"slot": row["slot"], "version": row["version"], "updated_at": _iso(row["updated_at"])}
            for row in rows
        ],
        "slots": list(rules.VERSION_SLOTS),
    }


def save_versions(conn: psycopg.Connection, body: Mapping) -> dict:
    repo.ensure_versions(conn)
    updates = dict(body.get("versions") or {})
    if body.get("slot"):
        updates[str(body["slot"])] = body.get("version")
    if not updates:
        raise PlatformBadRequest("没有要保存的版本位")
    for slot, version in updates.items():
        rules.require_slot(slot)
        if version is None or not str(version).strip():
            raise PlatformBadRequest(f"{slot} 的版本不能为空")
        repo.upsert_version(conn, slot, str(version).strip())
    return versions(conn)


# --------------------------------------------------------------------------
# 系统诊断
# --------------------------------------------------------------------------
def diagnostics(conn: psycopg.Connection) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT status, count(*) AS total FROM core_tasks GROUP BY status")
        counts = {row["status"]: row["total"] for row in cur.fetchall()}
        cur.execute("SELECT * FROM core_events ORDER BY occurred_at DESC LIMIT 50")
        events = [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "aggregate_type": row["aggregate_type"],
                "aggregate_id": str(row["aggregate_id"]),
                "delivery_status": row["delivery_status"],
                "occurred_at": _iso(row["occurred_at"]),
            }
            for row in cur.fetchall()
        ]
    return {
        "runtime": {
            "worker": {"pending": counts.get("pending", 0), "running": counts.get("running", 0)},
            "model": "real" if model_key_present() else "mock",
            "db": _db_health(conn)[0],
        },
        "connectors": connectors(conn)["items"],
        "versions": versions(conn)["items"],
        "health": health(conn),
        "events": events,
        "note": "系统诊断只读，不提供配置修改；事件最近 50 条",
    }
