"""B6C 横切接口：任务、事件、缺口、提示与文件流式下载。"""

from __future__ import annotations

import uuid
from datetime import datetime

import psycopg
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.api.deps import get_db
from app.api.errors import AppError
from app.core import files, queue

router = APIRouter(prefix="/api/v1/core", tags=["core-cross"])

TASK_STATUSES = ("pending", "running", "done", "failed", "interrupted", "cancelled", "dead")
CAPABILITY_GAPS = [
    ("platform_privacy", "平台无隐私级别参数：发出去即公开"),
    ("platform_ai_label", "视频无 AI 生成标识字段：只能写进文案"),
    ("platform_disclosure", "无付费合作披露参数：需到平台后台补标"),
]


def _uuid(value: str, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AppError(400, "request.invalid", f"{field} 不合法") from exc


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _task(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "kind": row["kind"],
        "status": row["status"],
        "attempts": row["attempts"],
        "max_attempts": row["max_attempts"],
        "reclaim_count": row["reclaim_count"],
        "lease_owner": row["lease_owner"],
        "lease_until": _iso(row["lease_until"]),
        "heartbeat_at": _iso(row["heartbeat_at"]),
        "last_error": row["last_error"],
        "error_kind": row["error_kind"],
        "payload": row["payload"],
        "store_id": None if row["store_id"] is None else str(row["store_id"]),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


@router.get("/tasks")
def tasks(
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if status is not None and status not in TASK_STATUSES:
        raise AppError(400, "request.invalid", "未知任务状态")
    with conn.cursor(row_factory=dict_row) as cur:
        if status is None:
            cur.execute(
                "SELECT * FROM core_tasks ORDER BY updated_at DESC LIMIT %s", (limit,)
            )
        else:
            cur.execute(
                "SELECT * FROM core_tasks WHERE status = %s ORDER BY updated_at DESC LIMIT %s",
                (status, limit),
            )
        rows = cur.fetchall()
    return {
        "items": [_task(row) for row in rows],
        "total": len(rows),
        "counts": _status_counts(conn),
    }


def _status_counts(conn: psycopg.Connection) -> dict[str, int]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT status, count(*) AS total FROM core_tasks GROUP BY status")
        counts = {status: 0 for status in TASK_STATUSES}
        for row in cur.fetchall():
            counts[row["status"]] = row["total"]
    return counts


@router.get("/tasks/{task_id}")
def task_detail(task_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM core_tasks WHERE id = %s", (_uuid(task_id, "task_id"),))
        row = cur.fetchone()
    if row is None:
        raise AppError(404, "not_found", "任务不存在")
    return _task(row)


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(task_id, "task_id")
    if not queue.retry_task(conn, target):
        raise AppError(409, "state.conflict", "只有失败 / 中断 / 死信任务才能重排")
    conn.commit()
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM core_tasks WHERE id = %s", (target,))
        row = cur.fetchone()
    return _task(row)


@router.get("/events")
def events(
    aggregate_type: str | None = Query(default=None),
    aggregate_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    clauses = []
    params: list[object] = []
    if aggregate_type:
        clauses.append("aggregate_type = %s")
        params.append(aggregate_type)
    if aggregate_id:
        clauses.append("aggregate_id = %s")
        params.append(_uuid(aggregate_id, "aggregate_id"))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT * FROM core_events {where} ORDER BY occurred_at DESC LIMIT %s",
            params,
        )
        rows = cur.fetchall()
    return {
        "items": [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "aggregate_type": row["aggregate_type"],
                "aggregate_id": str(row["aggregate_id"]),
                "delivery_status": row["delivery_status"],
                "payload": row["payload"],
                "occurred_at": _iso(row["occurred_at"]),
            }
            for row in rows
        ],
        "total": len(rows),
    }


@router.get("/gaps")
def gaps(conn: psycopg.Connection = Depends(get_db)) -> dict:
    groups: dict[str, list[dict]] = {"metric": [], "field": [], "capability": []}
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT * FROM core_gaps WHERE status = 'open' ORDER BY created_at DESC LIMIT 200"
        )
        for row in cur.fetchall():
            if row["kind"] in groups:
                groups[row["kind"]].append(
                    {
                        "id": str(row["id"]),
                        "kind": row["kind"],
                        "scope": row["scope"],
                        "ref_id": row["ref_id"],
                        "detail": row["detail"],
                        "for_date": _iso(row["for_date"]),
                    }
                )
        cur.execute(
            "SELECT * FROM ins_gaps ORDER BY report_date DESC LIMIT 100"
        )
        for row in cur.fetchall():
            groups["metric"].append(
                {
                    "id": str(row["id"]),
                    "kind": "metric",
                    "scope": "insight",
                    "ref_id": str(row["store_id"]),
                    "detail": f"{row['kind']} · {row['detail'] or ''}",
                    "for_date": _iso(row["report_date"]),
                }
            )
    groups["capability"].extend(
        {
            "id": f"capability:{key}",
            "kind": "capability",
            "scope": "platform",
            "ref_id": key,
            "detail": detail,
            "for_date": None,
        }
        for key, detail in CAPABILITY_GAPS
    )
    return {
        "groups": groups,
        "counts": {key: len(value) for key, value in groups.items()},
        "note": "三类缺口：指标缺口 / 字段待补 / 能力缺项；不报警、不阻断",
    }


@router.get("/notices")
def notices(conn: psycopg.Connection = Depends(get_db)) -> dict:
    items: list[dict] = []
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT platform_handle FROM cfg_accounts WHERE auth_status = 'expired' ORDER BY platform_handle"
        )
        for row in cur.fetchall():
            items.append(
                {
                    "kind": "authorization",
                    "level": "danger",
                    "message": f"{row['platform_handle']} 授权已过期，到配置管理重新授权",
                }
            )
        cur.execute("SELECT platform_handle FROM cfg_accounts WHERE quota_text IS NULL LIMIT 20")
        for row in cur.fetchall():
            items.append(
                {
                    "kind": "quota",
                    "level": "warn",
                    "message": f"{row['platform_handle']} 日配额待补（以平台返回为准）",
                }
            )
    if not items:
        items.append({"kind": "ok", "level": "ok", "message": "没有需要处理的全局提示"})
    return {"items": items, "total": len(items)}


class FileIn(BaseModel):
    path: str
    owner_domain: str
    mime: str = "application/octet-stream"
    store_id: str | None = None


@router.post("/files")
def register_file(body: FileIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    try:
        result = files.store_file(
            conn,
            path=body.path,
            owner_domain=body.owner_domain,
            mime=body.mime,
            store_id=_uuid(body.store_id, "store_id") if body.store_id else None,
        )
    except FileNotFoundError as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    conn.commit()
    return result


@router.get("/files/{file_id}")
def download_file(file_id: str, conn: psycopg.Connection = Depends(get_db)):
    row = files.get_file(conn, _uuid(file_id, "file_id"))
    if row is None:
        raise AppError(404, "not_found", "文件不存在")
    try:
        path = files.resolve_safe_path(row["path"])
    except PermissionError as exc:
        raise AppError(403, "permission.denied", str(exc)) from exc
    if not path.is_file():
        raise AppError(404, "not_found", "文件已不在磁盘")
    return StreamingResponse(
        files.iter_file(path),
        media_type=row["mime"],
        headers={"Content-Disposition": f'inline; filename="{path.name}"'},
    )
