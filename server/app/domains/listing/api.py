"""B2B 上架与 Listing：14 条接口（D3 §7.2）。"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.listing.application import service
from app.domains.listing.infrastructure import repo

router = APIRouter(prefix="/api/v1/listings", tags=["listing"])


def _uuid(value: str | None, field: str) -> uuid.UUID:
    if not value:
        raise AppError(400, "request.invalid", f"缺少 {field}")
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AppError(400, "request.invalid", f"{field} 不合法") from exc


def _guard(call):
    try:
        return call()
    except service.ListingNotFound as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    except service.ListingInvalid as exc:
        raise AppError(422, "rule.failed", str(exc)) from exc
    except service.ListingConflict as exc:
        raise AppError(409, "state.conflict", str(exc)) from exc


class ListingCreateIn(BaseModel):
    store_id: str | None = None
    product_id: str | None = None


class ListingPatchIn(BaseModel):
    version: int
    changes: dict = Field(default_factory=dict)


class ReadyIn(BaseModel):
    version: int


class BatchPrecheckIn(BaseModel):
    ids: list[str]


class PauseIn(BaseModel):
    version: int | None = None


def _listing(row) -> dict:
    return {
        "id": str(row["id"]),
        "store_id": str(row["store_id"]),
        "product_id": str(row["product_id"]),
        "title": row["title"],
        "status": row["status"],
        "version": row["version"],
        "category_leaf": row["category_leaf"],
        "price": None if row["price"] is None else str(row["price"]),
        "currency": row["currency"],
        "language": row["language"],
        "payload": row["source_snapshot"],
    }


@router.get("")
def list_listings(
    store_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    store = _uuid(store_id, "store_id")
    rows = repo.list_listings(conn, store, status)
    return {"items": [_listing(row) for row in rows], "total": len(rows)}


@router.get("/queue")
def queue(
    store_id: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    store = _uuid(store_id, "store_id")
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT q.*, l.title AS listing_title, l.product_id
            FROM lst_queue_items q
            JOIN lst_listings l ON l.id = q.listing_id
            WHERE q.store_id = %s
            ORDER BY q.seq
            """,
            (store,),
        )
        rows = cur.fetchall()
    return {
        "items": [
            {
                "id": str(row["id"]),
                "listing_id": str(row["listing_id"]),
                "listing_title": row["listing_title"],
                "product_id": str(row["product_id"]),
                "seq": row["seq"],
                "status": row["status"],
                "interval_sec": row["interval_sec"],
                "attempts": row["attempts"],
                "last_error": row["last_error"],
                "lease_until": None if row["lease_until"] is None else row["lease_until"].isoformat(),
            }
            for row in rows
        ],
        "total": len(rows),
    }


@router.get("/{listing_id}")
def get_listing(listing_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    row = repo.get_listing(conn, _uuid(listing_id, "listing_id"))
    if row is None:
        raise AppError(404, "not_found", "Listing 不存在")
    return _listing(row)


@router.post("")
def create_listing(
    body: ListingCreateIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    store = _uuid(body.store_id, "store_id")
    product = _uuid(body.product_id, "product_id")
    row, reused = _guard(lambda: service.create_listing(conn, store_id=store, product_id=product))
    conn.commit()
    return {**_listing(row), "reused": reused}


@router.patch("/{listing_id}")
def patch_listing(
    listing_id: str,
    body: ListingPatchIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target = _uuid(listing_id, "listing_id")
    row = _guard(
        lambda: service.patch_listing(
            conn, listing_id=target, version=body.version, changes=body.changes
        )
    )
    conn.commit()
    return _listing(row)


@router.post("/{listing_id}/precheck")
def precheck(listing_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(listing_id, "listing_id")
    result = _guard(lambda: service.run_precheck(conn, target))
    conn.commit()
    return result


@router.post("/precheck/batch")
def precheck_batch(
    body: BatchPrecheckIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    items = []
    for value in body.ids:
        target = _uuid(value, "listing_id")
        try:
            items.append({"id": value, "ok": True, "result": service.run_precheck(conn, target)})
        except service.ListingNotFound as exc:
            items.append({"id": value, "ok": False, "reasons": [str(exc)]})
    conn.commit()
    return {"items": items}


@router.post("/{listing_id}/ready")
def ready(
    listing_id: str, body: ReadyIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(listing_id, "listing_id")
    row = _guard(lambda: service.ready_listing(conn, target, body.version))
    conn.commit()
    return _listing(row)


@router.post("/{listing_id}/submit")
def submit(listing_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(listing_id, "listing_id")
    row = repo.get_listing(conn, target)
    if row is None:
        raise AppError(404, "not_found", "Listing 不存在")
    if row["status"] != "ready":
        raise AppError(409, "state.conflict", "只有可提交状态才能提交")
    with conn.cursor() as cur:
        cur.execute("UPDATE lst_listings SET status = 'submitted' WHERE id = %s", (target,))
        cur.execute(
            """
            INSERT INTO lst_queue_items (store_id, listing_id, seq, status, interval_sec)
            VALUES (%s, %s, 1, 'queued', 20)
            ON CONFLICT (listing_id) WHERE status IN ('queued', 'uploading') DO NOTHING
            """,
            (row["store_id"], target),
        )
    conn.commit()
    return _listing(repo.get_listing(conn, target))


@router.post("/{listing_id}/pause")
def pause(listing_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(listing_id, "listing_id")
    row = repo.get_listing(conn, target)
    if row is None:
        raise AppError(404, "not_found", "Listing 不存在")
    if row["status"] not in ("ready", "submitted", "online"):
        raise AppError(409, "state.conflict", "当前状态不能暂停")
    with conn.cursor() as cur:
        cur.execute("UPDATE lst_listings SET status = 'paused' WHERE id = %s", (target,))
        cur.execute(
            "UPDATE lst_queue_items SET status = 'paused' WHERE listing_id = %s AND status IN ('queued', 'uploading')",
            (target,),
        )
    conn.commit()
    return _listing(repo.get_listing(conn, target))


@router.post("/{listing_id}/resume")
def resume(listing_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(listing_id, "listing_id")
    row = repo.get_listing(conn, target)
    if row is None:
        raise AppError(404, "not_found", "Listing 不存在")
    if row["status"] != "paused":
        raise AppError(409, "state.conflict", "只有暂停状态才能恢复")
    with conn.cursor() as cur:
        cur.execute("UPDATE lst_listings SET status = 'ready' WHERE id = %s", (target,))
    conn.commit()
    return _listing(repo.get_listing(conn, target))


@router.post("/{listing_id}/sync")
def sync(listing_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(listing_id, "listing_id")
    row = repo.get_listing(conn, target)
    if row is None:
        raise AppError(404, "not_found", "Listing 不存在")
    if row["status"] != "submitted":
        raise AppError(409, "state.conflict", "只有已提交状态才能同步")
    with conn.cursor() as cur:
        cur.execute("UPDATE lst_listings SET status = 'online' WHERE id = %s", (target,))
    conn.commit()
    return _listing(repo.get_listing(conn, target))


@router.get("/{listing_id}/events")
def events(listing_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(listing_id, "listing_id")
    rows = repo.list_events(conn, target)
    return {
        "items": [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "payload": row["payload"],
                "occurred_at": row["occurred_at"].isoformat(),
            }
            for row in rows
        ]
    }


@router.post("/export")
def export(
    store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> StreamingResponse:
    store = _uuid(store_id, "store_id")
    rows = repo.list_listings(conn, store, None)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["ID", "商品", "标题", "状态", "Readiness", "图", "版本", "店铺"])
    for row in rows:
        payload = row["source_snapshot"] or {}
        precheck = payload.get("last_precheck") or {}
        if precheck.get("version") != row["version"]:
            readiness = "未跑"
        elif precheck.get("passed"):
            readiness = f"通过（硬错 0 · 提醒 {precheck.get('reminders', 0)}）"
        else:
            readiness = f"拦住（硬错 {precheck.get('hard_fail', '待补')}）"
        writer.writerow(
            [
                str(row["id"]),
                str(row["product_id"]),
                row["title"],
                row["status"],
                readiness,
                len(payload.get("images") or []),
                row["version"],
                store,
            ]
        )
    buffer.seek(0)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    filename = f"W6v2_TikTok上架_默认_{stamp}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )
