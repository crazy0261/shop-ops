"""B4 发布：15 条接口（D5 §7.2）。"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.publish.application import service
from app.domains.publish.infrastructure import repo

router = APIRouter(prefix="/api/v1/publish", tags=["publish"])


def _uuid(value: str | None, field: str, *, required: bool = True) -> uuid.UUID | None:
    if value is None or value == "":
        if required:
            raise AppError(400, "request.invalid", f"缺少 {field}")
        return None
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AppError(400, "request.invalid", f"{field} 不合法") from exc


def _guard(call):
    try:
        return call()
    except service.PublishNotFound as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    except service.PublishConflict as exc:
        raise AppError(409, "state.conflict", str(exc)) from exc
    except service.PublishBadRequest as exc:
        raise AppError(400, "request.invalid", str(exc)) from exc
    except service.PublishInvalid as exc:
        raise AppError(422, "rule.failed", str(exc)) from exc


class PlanCreateIn(BaseModel):
    store_id: str
    account_id: str
    content_type: str
    source_kind: str
    source_id: str | None = None
    channel: str = "sandbox"
    scheduled_at: datetime | None = None
    timezone: str | None = None
    language: str | None = None
    payload: dict = Field(default_factory=dict)


class PlanPatchIn(BaseModel):
    version: int
    changes: dict = Field(default_factory=dict)


class AuthorizeIn(BaseModel):
    version: int
    acknowledged: bool = False
    authorized_by: str = "运营"


class RescheduleIn(BaseModel):
    scheduled_at: datetime
    timezone: str


class HandoffReturnIn(BaseModel):
    post_url: str


@router.get("/plans")
def list_plans(
    store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    store = _uuid(store_id, "store_id")
    return _guard(lambda: service.list_plans(conn, store))


@router.get("/tracks")
def tracks(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.tracks(conn))


@router.get("/accounts")
def accounts(
    store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    store = _uuid(store_id, "store_id")
    return _guard(lambda: service.accounts(conn, store))


@router.get("/plans/{plan_id}")
def get_plan(plan_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(plan_id, "plan_id")
    return _guard(lambda: service.plan_detail(conn, target))


@router.post("/plans")
def create_plan(body: PlanCreateIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(
        lambda: service.create_plan(
            conn,
            store_id=body.store_id,
            account_id=body.account_id,
            content_type=body.content_type,
            source_kind=body.source_kind,
            source_id=body.source_id,
            channel=body.channel,
            scheduled_at=body.scheduled_at,
            timezone_name=body.timezone,
            language=body.language,
            payload=body.payload,
        )
    )
    conn.commit()
    return result


@router.patch("/plans/{plan_id}")
def patch_plan(
    plan_id: str, body: PlanPatchIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(
        lambda: service.update_plan(
            conn, plan_id=target, version=body.version, changes=body.changes
        )
    )
    conn.commit()
    return result


@router.post("/plans/{plan_id}/precheck")
def precheck(plan_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(lambda: service.run_precheck(conn, target))
    conn.commit()
    return result


@router.post("/plans/{plan_id}/platform-precheck")
def platform_precheck(plan_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(lambda: service.platform_precheck(conn, target))
    conn.commit()
    return result


@router.post("/plans/{plan_id}/authorize")
def authorize(
    plan_id: str, body: AuthorizeIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(
        lambda: service.authorize(
            conn,
            plan_id=target,
            version=body.version,
            acknowledged=body.acknowledged,
            authorized_by=body.authorized_by,
        )
    )
    conn.commit()
    return result


@router.post("/plans/{plan_id}/revoke")
def revoke(plan_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(lambda: service.revoke_authorization(conn, target))
    conn.commit()
    return result


@router.post("/plans/{plan_id}/publish-now")
def publish_now(plan_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(lambda: service.publish_now(conn, target))
    conn.commit()
    return result


@router.post("/plans/{plan_id}/reschedule")
def reschedule(
    plan_id: str, body: RescheduleIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(
        lambda: service.reschedule(
            conn,
            plan_id=target,
            scheduled_at=body.scheduled_at,
            timezone_name=body.timezone,
        )
    )
    conn.commit()
    return result


@router.get("/plans/{plan_id}/status")
def status(plan_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(lambda: service.query_status(conn, target))
    conn.commit()
    return result


@router.post("/plans/{plan_id}/handoff-return")
def handoff_return(
    plan_id: str, body: HandoffReturnIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(plan_id, "plan_id")
    result = _guard(
        lambda: service.handoff_return(conn, plan_id=target, post_url=body.post_url)
    )
    conn.commit()
    return result


@router.get("/plans/{plan_id}/receipt")
def receipt(plan_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(plan_id, "plan_id")
    return _guard(lambda: service.receipt(conn, target))


@router.post("/export")
def export(
    store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> StreamingResponse:
    store = _uuid(store_id, "store_id")
    rows = repo.list_plans(conn, store)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["计划号", "类型", "店铺", "账号", "排期", "时区", "本地态", "远端态", "渠道", "预检"]
    )
    for row in rows:
        precheck = repo.get_precheck(conn, row["id"], row["version"])
        remote = repo.get_remote(conn, row["id"])
        writer.writerow(
            [
                row["plan_no"],
                row["content_type"],
                str(row["store_id"]),
                str(row["account_id"]),
                row["scheduled_at"].isoformat() if row["scheduled_at"] else "",
                row["timezone"] or "",
                row["local_status"],
                "not_submitted" if remote is None else remote["remote_status"],
                row["channel"],
                "未跑" if precheck is None else ("通过" if precheck["passed"] else "拦住"),
            ]
        )
    buffer.seek(0)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    filename = f"发布计划_默认_{stamp}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
