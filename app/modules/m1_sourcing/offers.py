"""货源候选池：四入口统一采集、批次记账、供应商五项评分、候选决策、转商品档案。

口径：
- offer 字段缺失一律 NULL + missing_json，不用 0/默认分补齐；
- 供应商五项全有才计算总分，缺任一项 supplier_score=NULL；
- 商品档案转档时按字段逐条写 evidence，图片/变体落 product_images/product_variants。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, workspace as ws_mod
from core.errors import BadRequest, NotFound
from modules.m1_sourcing import service
from modules.m1_sourcing.adapters.base import RawImage, RawProduct, clean, decimal_str, int_or_none
from modules.m2_product import media

OFFER_STATUSES = ("candidate", "shortlisted", "picked", "rejected", "imported")
SUPPLIER_WEIGHTS = {
    "rating": 0.25,
    "repeat_rate": 0.30,
    "ship_48h": 0.15,
    "dropship": 0.15,
    "cross_border": 0.15,
}
JSON_COLUMNS = (
    "price_ladder_json", "stock_json", "freight_json", "attributes_json",
    "main_images_json", "detail_images_json", "fields_source_json", "missing_json", "raw_json",
)


def collect(
    adapter_name: str,
    ref: Any,
    *,
    workspace_id: str | None = None,
    actor: str = "api",
    limit: int | None = 500,
    persist: bool = True,
    source_refs: list[str] | None = None,
) -> dict:
    """四入口统一入口：链接批量 / 关键词快照 / CSV·XLSX / 收藏夹。"""
    ws = workspace_id or ws_mod.current_workspace()
    adapter = service.get_adapter(adapter_name)
    raws = adapter.fetch_many(ref)
    if limit:
        raws = raws[: int(limit)]
    if source_refs:
        wanted = {str(item) for item in source_refs}
        raws = [raw for raw in raws if raw.source_ref in wanted]

    existing = _existing_offers(ws, [raw.source_ref for raw in raws if raw.source_ref])
    seen: set[str] = set()
    summary = {
        "total": len(raws), "created": 0, "updated": 0, "skipped": 0,
        "conflict": 0, "rejected": 0, "missing_rows": 0,
    }
    missing_map: dict[str, list[str]] = {}
    rows: list[dict] = []
    collected_at = next((raw.collected_at for raw in raws if raw.collected_at), None) or _now()
    now = db.now_iso()
    batch_id = None

    conn = db.connect() if persist else None
    try:
        if persist:
            conn.execute("BEGIN IMMEDIATE")
        for raw in raws:
            offer_id = clean(raw.source_ref)
            if not offer_id or not clean(raw.title):
                summary["rejected"] += 1
                rows.append({"offer_id": offer_id, "action": "reject", "reason": "缺 offer_id 或标题；不占位建档",
                             "missing": raw.missing})
                continue
            if offer_id in seen:
                summary["conflict"] += 1
                rows.append({"offer_id": offer_id, "action": "conflict", "reason": "本批次重复 offer_id，已按去重处理",
                             "missing": raw.missing})
                continue
            seen.add(offer_id)
            candidate = _candidate(raw, adapter)
            missing_map[offer_id] = list(raw.missing)
            summary["missing_rows"] += 1 if raw.missing else 0

            if not persist:
                action = "update" if offer_id in existing else "create"
                summary["updated" if action == "update" else "created"] += 1
                rows.append({"offer_id": offer_id, "action": action, "title": candidate["title"], "missing": raw.missing})
                continue

            _upsert_supplier(conn, ws, raw, now)
            if offer_id in existing:
                changed = _update_offer(conn, ws, offer_id, candidate, now)
                if changed:
                    summary["updated"] += 1
                    rows.append({"offer_id": offer_id, "action": "update", "changed": changed, "missing": raw.missing})
                else:
                    summary["skipped"] += 1
                    rows.append({"offer_id": offer_id, "action": "skip", "reason": "字段无变化", "missing": raw.missing})
            else:
                _insert_offer(conn, ws, candidate, now)
                summary["created"] += 1
                existing[offer_id] = {"id": 1, "status": "candidate"}
                rows.append({"offer_id": offer_id, "action": "create", "title": candidate["title"], "missing": raw.missing})

        if persist:
            mode = _batch_mode(raws)
            status = "partial" if summary["conflict"] or summary["rejected"] else "done"
            batch_id = db.execute(
                "INSERT INTO sourcing_batches (workspace_id, adapter, ref, total, created, updated, skipped, conflict, "
                "rejected, missing_json, mode, collected_at, actor, status, started_at, finished_at, is_test, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ws, adapter.name, service._short_ref(ref), summary["total"], summary["created"], summary["updated"],
                    summary["skipped"], summary["conflict"], summary["rejected"],
                    json.dumps(missing_map, ensure_ascii=False),
                    mode, collected_at, actor, status, now, now, 1 if mode in {"fixture", "demo"} else 0, now,
                ),
                conn=conn,
            )
            events.emit(
                "sourcing.batch_collected", "sourcing_batch", batch_id,
                {"adapter": adapter.name, "mode": mode, "summary": summary, "ref": service._short_ref(ref)},
                actor=actor, workspace_id=ws, conn=conn,
            )
            conn.execute("COMMIT")
    except Exception:
        if persist and conn is not None:
            conn.execute("ROLLBACK")
        raise
    finally:
        # db.connect() 是线程级复用连接，不能在这里 close；否则同进程后续查询会报 closed database。
        pass

    return {
        "adapter": adapter.describe(),
        "batch_id": batch_id,
        "mode": _batch_mode(raws),
        "collected_at": collected_at,
        "summary": summary,
        "missing": missing_map,
        "rows": rows,
        "workspace_id": ws,
    }


def list_offers(
    *,
    workspace_id: str | None = None,
    status: str | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    ws = workspace_id or ws_mod.current_workspace()
    if status and status not in OFFER_STATUSES:
        raise BadRequest(f"候选状态不合法：{status}", "只能是 " + "/".join(OFFER_STATUSES), code="E_OFFER_STATUS")
    where = ["o.workspace_id = ?"]
    params: list[Any] = [ws]
    if status:
        where.append("o.status = ?")
        params.append(status)
    if q:
        where.append("(o.title LIKE ? OR o.offer_id LIKE ? OR o.supplier_name LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
    sql = (
        "SELECT o.*, s.rating AS supplier_rating, s.repeat_rate AS supplier_repeat_rate, "
        "s.ship_48h AS supplier_ship_48h, s.dropship AS supplier_dropship, "
        "s.cross_border AS supplier_cross_border, s.supplier_score, s.score_json AS supplier_score_json "
        "FROM sourcing_offers o LEFT JOIN suppliers s "
        "ON s.workspace_id = o.workspace_id AND s.supplier_id = o.supplier_id "
        "WHERE " + " AND ".join(where) + " ORDER BY o.updated_at DESC, o.id DESC LIMIT ? OFFSET ?"
    )
    rows = db.query(sql, params + [max(1, min(int(limit), 500)), max(0, int(offset))])
    total = db.query_one(
        "SELECT COUNT(*) AS n FROM sourcing_offers o WHERE " + " AND ".join(where), params
    )
    return {"rows": [_offer_public(row) for row in rows], "total": int(total["n"]) if total else 0}


def get_offer(offer_id: str, *, workspace_id: str | None = None) -> dict:
    ws = workspace_id or ws_mod.current_workspace()
    row = db.query_one(
        "SELECT o.*, s.rating AS supplier_rating, s.repeat_rate AS supplier_repeat_rate, "
        "s.ship_48h AS supplier_ship_48h, s.dropship AS supplier_dropship, "
        "s.cross_border AS supplier_cross_border, s.supplier_score, s.score_json AS supplier_score_json "
        "FROM sourcing_offers o LEFT JOIN suppliers s "
        "ON s.workspace_id = o.workspace_id AND s.supplier_id = o.supplier_id "
        "WHERE o.workspace_id = ? AND o.offer_id = ?",
        (ws, str(offer_id)),
    )
    if not row:
        raise NotFound(f"候选不存在：{offer_id}", "刷新候选池，或确认 offer_id 没抄错", code="E_OFFER_NOT_FOUND")
    return _offer_public(row)


def list_suppliers(*, workspace_id: str | None = None, limit: int = 200) -> list[dict]:
    ws = workspace_id or ws_mod.current_workspace()
    rows = db.query(
        "SELECT * FROM suppliers WHERE workspace_id = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
        (ws, max(1, min(int(limit), 500))),
    )
    out = []
    for row in rows:
        item = dict(row)
        item["score"] = _load_json(item.pop("score_json", None), {})
        item["rating_json"] = _load_json(item.pop("rating_json", None), {})
        item["certificates"] = _load_json(item.pop("certificates_json", None), [])
        item["missing_scores"] = [
            key for key in SUPPLIER_WEIGHTS
            if item.get(key) is None
        ]
        out.append(item)
    return out


def list_batches(*, workspace_id: str | None = None, limit: int = 50) -> list[dict]:
    ws = workspace_id or ws_mod.current_workspace()
    rows = db.query(
        "SELECT * FROM sourcing_batches WHERE workspace_id = ? ORDER BY id DESC LIMIT ?",
        (ws, max(1, min(int(limit), 200))),
    )
    out = []
    for row in rows:
        item = dict(row)
        item["missing"] = _load_json(item.pop("missing_json", None), {})
        out.append(item)
    return out


def set_offer_status(offer_id: str, status: str, *, workspace_id: str | None = None, actor: str = "api") -> dict:
    ws = workspace_id or ws_mod.current_workspace()
    allowed = {"candidate", "shortlisted", "picked", "rejected"}
    if status not in allowed:
        raise BadRequest(f"不能手工设为：{status}", "候选可设为 candidate/shortlisted/picked/rejected；imported 由转档自动写入", code="E_OFFER_STATUS")
    row = get_offer(offer_id, workspace_id=ws)
    old = row["status"]
    if old == status:
        return {"offer_id": offer_id, "status": status, "changed": False}
    now = db.now_iso()
    with db.tx() as conn:
        db.execute(
            "UPDATE sourcing_offers SET status = ?, updated_at = ? WHERE workspace_id = ? AND offer_id = ?",
            (status, now, ws, str(offer_id), ), conn=conn,
        )
        events.emit(
            "sourcing.offer_status_changed", "sourcing_offer", int(row["id"]),
            {"offer_id": offer_id, "from": old, "to": status, "actor": actor},
            actor=actor, workspace_id=ws, conn=conn,
        )
    return {"offer_id": offer_id, "status": status, "from": old, "changed": True}


def import_offers(
    offer_ids: list[str],
    *,
    workspace_id: str | None = None,
    actor: str = "api",
) -> dict:
    ws = workspace_id or ws_mod.current_workspace()
    ids = [str(item).strip() for item in offer_ids if str(item).strip()]
    if not ids:
        raise BadRequest("缺 offer_ids", "传 ['68000000068']", code="E_PARAM")
    rows = db.query(
        "SELECT * FROM sourcing_offers WHERE workspace_id = ? AND offer_id IN (" + ",".join("?" for _ in ids) + ")",
        [ws] + ids,
    )
    found = {str(row["offer_id"]): row for row in rows}
    summary = {"total": len(ids), "created": 0, "updated": 0, "skipped": 0, "failed": 0}
    products: list[dict] = []
    skipped: list[dict] = []
    for offer_id in ids:
        if offer_id not in found:
            summary["failed"] += 1
            skipped.append({"offer_id": offer_id, "reason": "候选不存在"})
            continue
        offer = _offer_public(found[offer_id])
        if offer["status"] == "rejected":
            summary["skipped"] += 1
            skipped.append({"offer_id": offer_id, "reason": "候选已 rejected，不转档"})
            continue
        product_info = _product_from_offer(offer, ws, actor)
        summary["created" if product_info["created"] else "updated"] += 1
        products.append(product_info)
        with db.tx() as conn:
            db.execute(
                "UPDATE sourcing_offers SET status = 'imported', updated_at = ? WHERE workspace_id = ? AND offer_id = ?",
                (db.now_iso(), ws, offer_id), conn=conn,
            )
    return {"summary": summary, "products": products, "skipped": skipped, "workspace_id": ws}


def import_offer(offer_id: str, *, workspace_id: str | None = None, actor: str = "api") -> dict:
    return import_offers([offer_id], workspace_id=workspace_id, actor=actor)


# ---------------------------------------------------------------- 候选写入

def _candidate(raw: RawProduct, adapter) -> dict:
    row = raw.to_offer_row()
    ladder = row.get("price_ladder") or []
    prices = [tier.get("price") for tier in ladder if tier.get("price")]
    price_min = row.get("price_min") or (min(prices) if prices else None)
    price_max = row.get("price_max") or (max(prices) if prices else None)
    return {
        "offer_id": row["offer_id"],
        "detail_url": row.get("detail_url"),
        "title": row.get("title"),
        "title_en": row.get("title_en"),
        "category_path": row.get("category_path"),
        "category_id": row.get("category_id"),
        "supplier_id": row.get("supplier_id"),
        "supplier_name": row.get("supplier_name"),
        "price_ladder_json": _json_text(ladder),
        "price_min": price_min,
        "price_max": price_max,
        "sample_price": price_min,
        "currency": "CNY",
        "moq": row.get("moq"),
        "stock": row.get("stock"),
        "stock_json": _json_text(row.get("stock_json")),
        "freight_json": _json_text(row.get("freight")),
        "weight_g": row.get("weight_g"),
        "dims_mm_json": _json_text(row.get("dims")),
        "dims_json": _json_text(row.get("dims")),
        "ship_from": row.get("ship_from"),
        "ship_48h": row.get("supplier", {}).get("ship_48h"),
        "dropship": row.get("supplier", {}).get("dropship"),
        "cross_border": row.get("supplier", {}).get("cross_border"),
        "packaging": row.get("packaging"),
        "pack_qty": row.get("pack_qty"),
        "attributes_json": _json_text(row.get("attributes")),
        "main_images_json": _json_text(row.get("images")),
        "detail_images_json": _json_text(row.get("images")),
        "video_url": row.get("video_url"),
        "price_note": row.get("price_note"),
        "raw_json": _json_text({"source": raw.raw, "variants": row.get("variants") or [], "adapter_note": raw.adapter_note}),
        "fields_source_json": _json_text(row.get("fields_source")),
        "missing_json": _json_text(row.get("missing")),
        "status": "candidate",
        "source_type": raw.source_type,
        "adapter": adapter.name,
        "source_mode": raw.source_mode,
        "collected_at": raw.collected_at or _now(),
        "is_test": 0 if raw.source_mode in {"openapi", "openapi_search", "openapi_detail", "live", "file"} else 1,
    }


OFFER_COLUMNS = (
    "offer_id", "detail_url", "title", "title_en", "category_path", "category_id",
    "supplier_id", "supplier_name", "price_ladder_json", "price_min", "price_max",
    "sample_price", "currency", "moq", "stock", "stock_json", "freight_json", "weight_g",
    "dims_mm_json", "dims_json", "ship_from", "ship_48h", "dropship", "cross_border",
    "packaging", "pack_qty", "attributes_json", "main_images_json", "detail_images_json",
    "video_url", "price_note", "raw_json", "fields_source_json", "missing_json",
    "status", "source_type", "adapter", "source_mode", "collected_at", "is_test",
)


def _insert_offer(conn, ws: str, candidate: dict, now: str) -> int:
    values = [candidate.get(column) for column in OFFER_COLUMNS]
    return db.execute(
        "INSERT INTO sourcing_offers (workspace_id, " + ", ".join(OFFER_COLUMNS) + ", created_at, updated_at) "
        "VALUES (?, " + ", ".join("?" for _ in OFFER_COLUMNS) + ", ?, ?)",
        [ws] + values + [now, now], conn=conn,
    )


def _update_offer(conn, ws: str, offer_id: str, candidate: dict, now: str) -> list[str]:
    existing = db.query_one(
        "SELECT * FROM sourcing_offers WHERE workspace_id = ? AND offer_id = ?", (ws, offer_id)
    )
    if not existing:
        return []
    changed: list[str] = []
    values: list[Any] = []
    columns: list[str] = []
    for column in OFFER_COLUMNS:
        if column in {"offer_id", "status", "is_test"}:
            continue
        new = candidate.get(column)
        old = existing.get(column)
        if new in (None, "", "[]", "{}"):
            continue
        if not _same_value(column, old, new):
            columns.append(column)
            values.append(new)
    # missing_json 即使变短也要更新，避免旧缺失残留
    if not _same_value("missing_json", existing.get("missing_json"), candidate.get("missing_json")):
        columns.append("missing_json")
        values.append(candidate.get("missing_json"))
    if not columns:
        return []
    assignments = ", ".join(f"{column} = ?" for column in columns)
    db.execute(
        f"UPDATE sourcing_offers SET {assignments}, updated_at = ? WHERE workspace_id = ? AND offer_id = ?",
        values + [now, ws, offer_id], conn=conn,
    )
    return columns


def _existing_offers(ws: str, offer_ids: list[str]) -> dict[str, dict]:
    ids = [str(item) for item in offer_ids if item]
    if not ids:
        return {}
    rows = db.query(
        "SELECT id, offer_id, title, status FROM sourcing_offers WHERE workspace_id = ? AND offer_id IN ("
        + ",".join("?" for _ in ids) + ")",
        [ws] + ids,
    )
    return {str(row["offer_id"]): row for row in rows}


def _same_value(column: str, old: Any, new: Any) -> bool:
    if old in (None, "") and new in (None, ""):
        return True
    if column in JSON_COLUMNS:
        return _load_json(old, None) == _load_json(new, None)
    if column in {"moq", "stock", "weight_g", "pack_qty"}:
        return int_or_none(old) == int_or_none(new)
    return str(old).strip() == str(new).strip()


# ---------------------------------------------------------------- 供应商

def _upsert_supplier(conn, ws: str, raw: RawProduct, now: str) -> None:
    supplier = dict(raw.supplier or {})
    supplier_id = clean(supplier.get("supplier_id") or raw.supplier_id)
    name = clean(supplier.get("shop_name") or raw.supplier_name)
    if not supplier_id and name:
        supplier_id = "LOCAL-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
    if not supplier_id:
        return
    incoming = {
        "name": name or supplier_id,
        "company_name": clean(supplier.get("company_name")),
        "seller_nick": clean(supplier.get("seller_nick")),
        "shop_url": clean(supplier.get("shop_url")),
        "location": clean(supplier.get("location")),
        "rating": _rating(supplier.get("rating")),
        "repeat_rate": _ratio(supplier.get("repeat_rate")),
        "ship_48h": _tri(supplier.get("ship_48h")),
        "dropship": _tri(supplier.get("dropship")),
        "cross_border": _tri(supplier.get("cross_border")),
        "years": int_or_none(supplier.get("years")),
        "response_rate": _ratio(supplier.get("response_rate")),
        "dispute_rate": _ratio(supplier.get("dispute_rate")),
        "certificates_json": _json_text(supplier.get("certificates")),
        "rating_json": _json_text(supplier.get("rating_json") or {}),
        "raw_json": _json_text(supplier),
        "source_mode": raw.source_mode or supplier.get("source_mode") or "fixture",
        "collected_at": raw.collected_at or _now(),
    }
    existing_row = conn.execute(
        "SELECT * FROM suppliers WHERE workspace_id = ? AND supplier_id = ?", (ws, supplier_id)
    ).fetchone()
    existing = dict(existing_row) if existing_row else None
    merged = dict(existing or {})
    for key, value in incoming.items():
        if value is not None and value != "":
            merged[key] = value
    score, score_json = _supplier_score(merged)
    columns = [
        "name", "company_name", "seller_nick", "shop_url", "location", "rating", "repeat_rate",
        "ship_48h", "dropship", "cross_border", "years", "response_rate", "dispute_rate",
        "certificates_json", "rating_json", "raw_json", "source_mode", "collected_at",
    ]
    if existing:
        assignments = ", ".join(f"{column} = ?" for column in columns)
        db.execute(
            f"UPDATE suppliers SET {assignments}, supplier_score = ?, score_json = ?, updated_at = ? "
            "WHERE workspace_id = ? AND supplier_id = ?",
            [merged.get(column) for column in columns] + [score, score_json, now, ws, supplier_id],
            conn=conn,
        )
    else:
        db.execute(
            "INSERT INTO suppliers (workspace_id, supplier_id, " + ", ".join(columns) +
            ", supplier_score, score_json, is_test, created_at, updated_at) VALUES (?, ?, " +
            ", ".join("?" for _ in columns) + ", ?, ?, 1, ?, ?)",
            [ws, supplier_id] + [merged.get(column) for column in columns] + [score, score_json, now, now],
            conn=conn,
        )


def _supplier_score(values: dict) -> tuple[float | None, str]:
    missing = [key for key in SUPPLIER_WEIGHTS if values.get(key) is None]
    payload = {
        "weights": SUPPLIER_WEIGHTS,
        "missing": missing,
        "score": None,
        "note": "五项评分全有才计算总分；缺项不补默认分",
    }
    if missing:
        return None, json.dumps(payload, ensure_ascii=False)
    rating = float(values["rating"])
    rating_norm = rating / 5.0 if rating > 1 else rating
    repeat = float(values["repeat_rate"])
    repeat = repeat / 100.0 if repeat > 1 else repeat
    score = (
        rating_norm * SUPPLIER_WEIGHTS["rating"]
        + repeat * SUPPLIER_WEIGHTS["repeat_rate"]
        + int(values["ship_48h"]) * SUPPLIER_WEIGHTS["ship_48h"]
        + int(values["dropship"]) * SUPPLIER_WEIGHTS["dropship"]
        + int(values["cross_border"]) * SUPPLIER_WEIGHTS["cross_border"]
    ) * 100
    score = round(max(0.0, min(100.0, score)), 1)
    payload["score"] = score
    return score, json.dumps(payload, ensure_ascii=False)


def _rating(value: Any) -> float | None:
    number = _float(value)
    if number is None or number < 0 or number > 5:
        return None
    return round(number, 2)


def _ratio(value: Any) -> float | None:
    number = _float(value)
    if number is None:
        return None
    if number > 1:
        number = number / 100.0
    return round(number, 4) if 0 <= number <= 1 else None


def _tri(value: Any) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return int(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "是", "支持"}:
        return 1
    if text in {"0", "false", "no", "n", "否", "不支持"}:
        return 0
    return None


def _float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace("%", ""))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 转商品档案

def _product_from_offer(offer: dict, ws: str, actor: str) -> dict:
    title = _example_title(offer.get("title"))
    existing = db.query_one(
        "SELECT * FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, str(offer["offer_id"]))
    )
    now = db.now_iso()
    source = offer.get("source_type") or "manual"
    confidence = 0.95 if offer.get("source_mode") == "file" else (0.85 if offer.get("source_mode") == "fixture" else 0.80)
    price_ladder = _load_json(offer.get("price_ladder_json"), [])
    attrs = _load_json(offer.get("attributes_json"), {})
    dims = _load_json(offer.get("dims_json"), {}) or _load_json(offer.get("dims_mm_json"), {})
    raw_blob = _load_json(offer.get("raw_json"), {})
    variants = raw_blob.get("variants") if isinstance(raw_blob, dict) else []
    main_images = _load_json(offer.get("main_images_json"), [])
    cost = offer.get("price_min") or offer.get("sample_price") or _min_price(price_ladder)
    dims_text = json.dumps(dims, ensure_ascii=False) if dims else None
    status = existing["status"] if existing and existing.get("status") == "locked" else "enriched"
    fields = _product_field_rows(offer, title, cost, dims, attrs, price_ladder, source, confidence)

    with db.tx() as conn:
        if existing:
            product_id = int(existing["id"])
            db.execute(
                "UPDATE products SET title = ?, title_en = ?, detail_url = ?, category_id = ?, cost_cny = ?, "
                "weight_g = ?, dims_json = ?, dims_mm_json = ?, attributes_json = ?, pack_qty = ?, "
                "status = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
                (
                    title, offer.get("title_en"), offer.get("detail_url"), offer.get("category_id"), cost,
                    offer.get("weight_g"), dims_text, dims_text, _json_text(attrs), offer.get("pack_qty"),
                    status, now, product_id, ws,
                ),
                conn=conn,
            )
            _upsert_product_fields(conn, ws, product_id, fields, now)
            created = False
        else:
            product_id = db.execute(
                "INSERT INTO products (workspace_id, source_type, source_ref, title, title_en, detail_url, category_id, "
                "cost_cny, weight_g, dims_json, dims_mm_json, attributes_json, pack_qty, unit, status, is_test, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ws, source, offer["offer_id"], title, offer.get("title_en"), offer.get("detail_url"),
                    offer.get("category_id"), cost, offer.get("weight_g"), dims_text, dims_text,
                    _json_text(attrs), offer.get("pack_qty"), "件", status,
                    0 if offer.get("source_mode") in {"openapi_search", "openapi_detail", "live", "file"} else 1,
                    now, now,
                ),
                conn=conn,
            )
            _upsert_product_fields(conn, ws, product_id, fields, now)
            created = True
        events.emit(
            "product.imported", "product", product_id,
            {"source_type": source, "source_ref": offer["offer_id"], "created": created, "from_offer": True},
            actor=actor, workspace_id=ws, conn=conn,
        )

    raw_for_media = _offer_raw_for_media(offer, main_images)
    image_info = service._store_images(raw_for_media, product_id, ws, actor)
    images_added = _insert_product_images(ws, product_id, image_info.get("assets") or [], now)
    variants_added = _insert_product_variants(ws, product_id, variants or [], now)
    return {
        "product_id": product_id,
        "offer_id": offer["offer_id"],
        "title": title,
        "created": created,
        "fields": len(fields),
        "images": images_added,
        "variants": variants_added,
        "missing": [key for key, value in ((row["key"], row["value"]) for row in fields) if value in (None, "")],
    }


def _product_field_rows(offer, title, cost, dims, attrs, price_ladder, source, confidence) -> list[dict]:
    evidence_base = {
        "adapter": offer.get("adapter"),
        "offer_id": offer.get("offer_id"),
        "detail_url": offer.get("detail_url"),
        "source_mode": offer.get("source_mode"),
        "collected_at": offer.get("collected_at"),
    }

    def row(key: str, value: Any, unit: str | None = None) -> dict:
        return {
            "key": key,
            "value": None if value in (None, "") else str(value),
            "unit": unit,
            "source": source if value not in (None, "") else "missing",
            "confidence": confidence if value not in (None, "") else None,
            "evidence": json.dumps(
                {**evidence_base, "field": key, "value": value, "missing": value in (None, "")},
                ensure_ascii=False,
            ),
        }

    rows = [
        row("title", title),
        row("title_en", offer.get("title_en")),
        row("category_id", offer.get("category_id")),
        row("category_path", offer.get("category_path")),
        row("cost_cny", cost, "CNY"),
        row("price_ladder", json.dumps(price_ladder, ensure_ascii=False) if price_ladder else None),
        row("moq", offer.get("moq"), "件"),
        row("stock", offer.get("stock"), "件"),
        row("weight_g", offer.get("weight_g"), "g"),
        row("dims", json.dumps(dims, ensure_ascii=False) if dims else None, "mm"),
        row("shipping_from", offer.get("ship_from")),
        row("supplier_id", offer.get("supplier_id")),
        row("supplier_name", offer.get("supplier_name")),
        row("detail_url", offer.get("detail_url")),
    ]
    for key, value in (attrs or {}).items():
        rows.append(row(str(key), value))
    # 货源必填但档案也需要的字段：显式 NULL，不填 0/均值
    required = {"title", "cost_cny", "weight_g", "dims", "category_id"}
    present = {item["key"] for item in rows if item["value"] not in (None, "")}
    for key in sorted(required - present):
        rows.append(row(key, None))
    return rows


def _upsert_product_fields(conn, ws: str, product_id: int, rows: list[dict], now: str) -> None:
    for row in rows:
        existing_row = conn.execute(
            "SELECT id, source FROM product_fields WHERE workspace_id = ? AND product_id = ? AND key = ?",
            (ws, product_id, row["key"]),
        ).fetchone()
        existing = dict(existing_row) if existing_row else None
        if existing:
            if existing.get("source") == "manual":
                continue
            db.execute(
                "UPDATE product_fields SET value = ?, unit = ?, source = ?, confidence = ?, evidence = ?, "
                "updated_by = ?, updated_at = ? WHERE id = ?",
                (row["value"], row["unit"], row["source"], row["confidence"], row["evidence"],
                 "m1_import", now, existing["id"]),
                conn=conn,
            )
        else:
            db.execute(
                "INSERT INTO product_fields (workspace_id, product_id, key, value, unit, source, confidence, "
                "evidence, updated_by, is_test, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                (ws, product_id, row["key"], row["value"], row["unit"], row["source"], row["confidence"],
                 row["evidence"], "m1_import", now),
                conn=conn,
            )


def _insert_product_images(ws: str, product_id: int, assets: list[dict], now: str) -> int:
    added = 0
    for index, item in enumerate(assets):
        path = item.get("stored_path")
        if not path:
            continue
        exists = db.query_one(
            "SELECT 1 AS x FROM product_images WHERE workspace_id = ? AND product_id = ? AND local_path = ?",
            (ws, product_id, str(path)),
        )
        meta = _image_meta(Path(path))
        if exists:
            db.execute(
                "UPDATE product_images SET width = ?, height = ?, sha256 = ?, phash = ? "
                "WHERE workspace_id = ? AND product_id = ? AND local_path = ?",
                (meta.get("width"), meta.get("height"), meta.get("sha256"), item.get("phash"),
                 ws, product_id, str(path)),
            )
            continue
        db.execute(
            "INSERT INTO product_images (workspace_id, product_id, role, local_path, width, height, sha256, phash, "
            "sort, is_test, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (ws, product_id, "main" if index == 0 else "gallery", str(path), meta.get("width"), meta.get("height"),
             meta.get("sha256"), item.get("phash"), index, now),
        )
        added += 1
    return added


def _insert_product_variants(ws: str, product_id: int, variants: list, now: str) -> int:
    added = 0
    for index, variant in enumerate(variants):
        if not isinstance(variant, dict):
            continue
        name = clean(variant.get("variant_name") or variant.get("spec") or variant.get("name"))
        sku = clean(variant.get("merchant_sku") or variant.get("sku"))
        if not name and not sku:
            continue
        exists = db.query_one(
            "SELECT 1 AS x FROM product_variants WHERE workspace_id = ? AND product_id = ? AND merchant_sku = ?",
            (ws, product_id, sku),
        )
        if exists and sku:
            continue
        db.execute(
            "INSERT INTO product_variants (workspace_id, product_id, variant_name, merchant_sku, stock, price, "
            "promo_price, position, is_test, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (ws, product_id, name, sku, int_or_none(variant.get("stock")),
             decimal_str(variant.get("price")), decimal_str(variant.get("promo_price")), index, now),
        )
        added += 1
    return added


def _offer_raw_for_media(offer: dict, images: list) -> RawProduct:
    raw_images = []
    for item in images or []:
        if not isinstance(item, dict):
            continue
        if item.get("path"):
            raw_images.append(RawImage(path=item["path"], origin=item.get("origin") or "generated",
                                       license_note=item.get("license_note") or "货源样例素材，仅本地演示"))
        elif item.get("url"):
            raw_images.append(RawImage(url=item["url"], origin=item.get("origin") or offer.get("source_type") or "1688",
                                       license_note=item.get("license_note") or "货源图，仅内部档案；上架前需授权确认"))
    return RawProduct(
        source_type=offer.get("source_type") or "manual",
        source_ref=str(offer.get("offer_id")),
        title=offer.get("title"),
        source_mode=offer.get("source_mode") or "fixture",
        images=raw_images,
    )


def _image_meta(path: Path) -> dict:
    result: dict[str, Any] = {}
    if not path.exists():
        return result
    result["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        proc = subprocess.run(
            ["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
            capture_output=True, text=True, timeout=10, check=False,
        )
        width = re.search(r"pixelWidth:\s*(\d+)", proc.stdout or "")
        height = re.search(r"pixelHeight:\s*(\d+)", proc.stdout or "")
        if width and height:
            result["width"], result["height"] = int(width.group(1)), int(height.group(1))
    except Exception:
        pass
    return result


def _example_title(value: Any) -> str | None:
    text = clean(value)
    if not text:
        return None
    text = text.replace("Demo", "").replace("demo", "").strip(" -·")
    if text.startswith("示例 ·"):
        return text
    return "示例 · " + text


def _min_price(ladder: list) -> str | None:
    prices = [tier.get("price") for tier in ladder if isinstance(tier, dict) and tier.get("price")]
    return min(prices) if prices else None


# ---------------------------------------------------------------- 序列化

def _offer_public(row: dict) -> dict:
    item = dict(row)
    for column in JSON_COLUMNS:
        if column in item:
            item[column] = _load_json(item[column], [] if column.endswith("images_json") or column == "missing_json" else {})
    item["price_ladder"] = item.get("price_ladder_json") or []
    item["attributes"] = item.get("attributes_json") or {}
    item["images"] = item.get("main_images_json") or []
    item["missing"] = item.get("missing_json") or []
    item["supplier"] = {
        "supplier_id": item.get("supplier_id"),
        "name": item.get("supplier_name"),
        "rating": item.get("supplier_rating"),
        "repeat_rate": item.get("supplier_repeat_rate"),
        "ship_48h": item.get("supplier_ship_48h"),
        "dropship": item.get("supplier_dropship"),
        "cross_border": item.get("supplier_cross_border"),
        "score": item.get("supplier_score"),
        "score_detail": _load_json(item.pop("supplier_score_json", None), {}),
        "missing_scores": [
            key for key in SUPPLIER_WEIGHTS
            if item.get(f"supplier_{key}") is None
        ],
    }
    return item


def _load_json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    try:
        parsed = json.loads(str(value))
        return parsed
    except (TypeError, ValueError):
        return default


def _json_text(value: Any) -> str | None:
    if value in (None, "", [], {}):
        return None
    return json.dumps(value, ensure_ascii=False, default=str)


def _batch_mode(raws: list[RawProduct]) -> str:
    modes = sorted({str(raw.source_mode or "fixture") for raw in raws})
    return ",".join(modes) if modes else "fixture"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
