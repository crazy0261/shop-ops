"""B6 店铺与配置：12 条接口 + 删除 + 导出。"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.settings.application import service

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


def _guard(call):
    try:
        return call()
    except service.SettingsNotFound as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    except service.SettingsConflict as exc:
        raise AppError(409, "state.conflict", str(exc)) from exc
    except service.SettingsBadRequest as exc:
        raise AppError(400, "request.invalid", str(exc)) from exc


class StoreCreateIn(BaseModel):
    name: str
    alias: str
    country: str
    authorization_url: str
    app_key: str
    app_secret: str
    is_test: bool = False


class StoreUpdateIn(BaseModel):
    name: str | None = None
    alias: str | None = None
    country: str | None = None
    authorization_url: str | None = None
    app_key: str | None = None
    app_secret: str | None = None


class StatusIn(BaseModel):
    status: str


class AccountCreateIn(BaseModel):
    platform_handle: str
    display_name: str | None = None
    auth_status: str = "not_authorized"
    access_token: str | None = None


class AccountUpdateIn(BaseModel):
    display_name: str | None = None
    auth_status: str | None = None
    access_token: str | None = None


class PluginIn(BaseModel):
    fields: dict = Field(default_factory=dict)


class RotateIn(BaseModel):
    value: str


@router.get("/stores")
def stores(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.stores(conn))


@router.post("/stores")
def create_store(body: StoreCreateIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(lambda: service.create_store(conn, body=body.model_dump()))
    conn.commit()
    return result


@router.patch("/stores/{store_id}")
def update_store(
    store_id: str, body: StoreUpdateIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.update_store(conn, store_id=store_id, body=body.model_dump())
    )
    conn.commit()
    return result


@router.post("/stores/{store_id}/disable")
def store_status(
    store_id: str, body: StatusIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.set_store_status(conn, store_id=store_id, status=body.status)
    )
    conn.commit()
    return result


@router.delete("/stores/{store_id}")
def delete_store(store_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(lambda: service.delete_store(conn, store_id=store_id))
    conn.commit()
    return result


@router.get("/stores/{store_id}/accounts")
def accounts(store_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.accounts(conn, store_id=store_id))


@router.post("/stores/{store_id}/accounts")
def create_account(
    store_id: str, body: AccountCreateIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.create_account(conn, store_id=store_id, body=body.model_dump())
    )
    conn.commit()
    return result


@router.patch("/accounts/{account_id}")
def update_account(
    account_id: str, body: AccountUpdateIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.update_account(conn, account_id=account_id, body=body.model_dump())
    )
    conn.commit()
    return result


@router.get("/plugins")
def plugins(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.plugins(conn))


@router.put("/plugins/{kind}")
def save_plugin(
    kind: str, body: PluginIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(lambda: service.save_plugin(conn, kind=kind, body=body.model_dump()))
    conn.commit()
    return result


@router.post("/plugins/{kind}/test")
def test_plugin(kind: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(lambda: service.test_plugin(conn, kind=kind))
    conn.commit()
    return result


@router.get("/authorize-url")
def authorize_url(
    store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(lambda: service.authorize_url(conn, store_id=store_id))
    conn.commit()
    return result


@router.post("/credentials/{credential_id}/rotate")
def rotate(
    credential_id: str, body: RotateIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.rotate_credential(conn, credential_id=credential_id, value=body.value)
    )
    conn.commit()
    return result


@router.get("/export")
def export(
    kind: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> StreamingResponse:
    data = _guard(lambda: service.export_settings(conn, kind=kind))
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    if kind == "stores":
        writer.writerow(["别名", "名称", "国家", "状态", "授权域名", "应用密钥", "应用密码"])
        for row in data["rows"]:
            writer.writerow(
                [row["alias"], row["name"], row["country"], row["status"],
                 row["authorization_domain"], row["app_key"], row["app_secret"]]
            )
        filename = f"店铺配置_默认_{datetime.now(timezone.utc):%Y%m%d%H%M%S}.csv"
    else:
        writer.writerow(["插件", "名称", "配置", "密钥"])
        for row in data["rows"]:
            writer.writerow([row["kind"], row["name"], row["config"], row["secrets"]])
        filename = f"插件配置_默认_{datetime.now(timezone.utc):%Y%m%d%H%M%S}.csv"
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
