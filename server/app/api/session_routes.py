"""会话四条接口中的登录、查询与退出；切换店铺见票 06。"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.api.deps import get_db, get_settings
from app.api.errors import AppError
from app.config import Settings
from app.core import session as session_logic
from app.core import session_store
from app.shared.time import utc_now

router = APIRouter(prefix="/api/v1/core/session", tags=["core-session"])


class LoginBody(BaseModel):
    password: str


class SwitchStoreBody(BaseModel):
    store_id: str | None = None


def _session_from_cookie(
    request: Request,
    conn: psycopg.Connection,
) -> tuple[str, dict]:
    token = request.cookies.get(session_logic.COOKIE_NAME)
    if not token:
        raise AppError(401, "auth.required", "请先登录")
    digest = session_logic.token_digest(token)
    row = session_store.find_session(conn, digest)
    if row is None:
        raise AppError(401, "auth.required", "请先登录")
    if session_logic.is_expired(row["expires_at"], utc_now()):
        session_store.delete_session(conn, digest)
        conn.commit()
        raise AppError(401, "auth.expired", "登录已过期，请重新登录")
    return token, dict(row)


def _session_payload(row: dict) -> dict:
    return {
        "store": session_store.store_payload(row),
        "expires_at": row["expires_at"].isoformat(),
    }


@router.post("")
def login(
    body: LoginBody,
    response: Response,
    settings: Settings = Depends(get_settings),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if not session_logic.password_matches(settings.app_password, body.password):
        raise AppError(401, "auth.failed", "口令不正确")

    token = session_logic.generate_token()
    digest = session_logic.token_digest(token)
    expires_at = utc_now() + timedelta(hours=settings.app_session_ttl_hours)
    store = session_store.first_enabled_store(conn)
    session_store.create_session(
        conn,
        digest=digest,
        expires_at=expires_at,
        store_id=store["id"] if store else None,
    )
    conn.commit()

    response.set_cookie(
        session_logic.COOKIE_NAME,
        token,
        max_age=settings.app_session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {
        "store": session_store.store_payload(store),
        "expires_at": expires_at.isoformat(),
    }


@router.put("/current-store")
def switch_store(
    body: SwitchStoreBody,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    _, session_row = _session_from_cookie(request, conn)

    if not body.store_id:
        raise AppError(400, "store.required", "缺少 store_id")
    try:
        store_id = UUID(body.store_id)
    except ValueError as exc:
        raise AppError(404, "store.not_found", "店铺不存在") from exc

    store = session_store.find_any_store(conn, store_id)
    if store is None:
        raise AppError(404, "store.not_found", "店铺不存在")
    if store["status"] != "enabled":
        raise AppError(409, "store.disabled", "店铺已停用")

    session_store.set_current_store(conn, session_row["session_id"], store_id)
    conn.commit()
    return {"store": session_store.store_payload(store)}


@router.get("")
def current_session(
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    _, row = _session_from_cookie(request, conn)
    session_store.touch_session(conn, row["session_id"], utc_now())
    conn.commit()
    return _session_payload(row)


@router.delete("", status_code=204)
def logout(
    request: Request,
    response: Response,
    conn: psycopg.Connection = Depends(get_db),
) -> Response:
    token = request.cookies.get(session_logic.COOKIE_NAME)
    if token:
        session_store.delete_session(conn, session_logic.token_digest(token))
        conn.commit()
    response.status_code = 204
    response.delete_cookie(session_logic.COOKIE_NAME, path="/")
    return response
