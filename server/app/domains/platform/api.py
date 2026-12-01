"""B9 平台与模型：健康、连接器、任务类型、调用、诊断与版本。"""

from __future__ import annotations

import uuid

import psycopg
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.platform.application import service
from app.domains.platform.domain import rules

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])


def _guard(call):
    try:
        return call()
    except service.PlatformNotFound as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    except service.PlatformBadRequest as exc:
        raise AppError(400, "request.invalid", str(exc)) from exc
    except rules.PlatformError as exc:
        raise AppError(400, "request.invalid", str(exc)) from exc


class CallIn(BaseModel):
    capability: str
    prompt: str
    store_id: str | None = None


class VersionsIn(BaseModel):
    versions: dict | None = None
    slot: str | None = None
    version: str | None = None


@router.get("/health")
def health(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.health(conn))


@router.get("/connectors")
def connectors(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.connectors(conn))


@router.post("/connectors/{key}/selftest")
def selftest(key: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(lambda: service.selftest(conn, key))
    conn.commit()
    return result


@router.get("/models/task-types")
def task_types() -> dict:
    return {"items": list(rules.CAPABILITIES), "total": len(rules.CAPABILITIES)}


@router.post("/models/calls")
def create_call(body: CallIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    store = None
    if body.store_id:
        try:
            store = uuid.UUID(body.store_id)
        except ValueError as exc:
            raise AppError(400, "request.invalid", "store_id 不合法") from exc
    result = _guard(
        lambda: service.call_model(
            conn, capability=body.capability, prompt=body.prompt, store_id=store
        )
    )
    conn.commit()
    return result


@router.get("/models/calls")
def list_calls(
    store_id: str | None = Query(default=None),
    capability: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(
        lambda: service.list_calls(
            conn,
            store_id=store_id,
            capability=capability,
            status=status,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/models/calls/{call_id}")
def call_detail(call_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    try:
        target = uuid.UUID(call_id)
    except ValueError as exc:
        raise AppError(400, "request.invalid", "call_id 不合法") from exc
    return _guard(lambda: service.call_detail(conn, target))


@router.get("/diagnostics")
def diagnostics(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.diagnostics(conn))


@router.get("/versions")
def versions(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.versions(conn))


@router.put("/versions")
def save_versions(body: VersionsIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(lambda: service.save_versions(conn, body.model_dump()))
    conn.commit()
    return result
