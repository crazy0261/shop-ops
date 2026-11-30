"""商品档案服务：CRUD、字段来源、素材血缘、完整度、事件时间线。

所有写操作都带 workspace_id，并落一条 events（product.created / product.field_changed /
product.status_changed / product.media_attached / export.csv）。
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any

from core import db, events, guard
from core.errors import BadRequest, NotFound
from modules.m1_sourcing.adapters.base import decimal_str, dims_mm, weight_g
from modules.m2_product import media, templates

STATUSES = ("draft", "enriched", "ready", "locked", "listed", "archived")
SOURCE_TYPES = ("1688", "own", "erp", "manual", "pod", "tiktok_shop")
BASE_FIELD_KEYS = ("title", "cost_cny", "weight_g", "dims", "category_id", "category_path")


# ---------------------------------------------------------------- 查询

def list_products(
    *,
    workspace_id: str,
    source_type: str | None = None,
    status: str | None = None,
    q: str | None = None,
    has_image: bool | None = None,
    min_completeness: int | None = None,
    max_completeness: int | None = None,
    category_id: str | None = None,
    exclude_archived: bool = False,
    attention: bool = False,
    ready_ok: bool = False,
    unlisted: bool = False,
    stock_state: str | None = None,
    ids: list[int] | None = None,
    page: int = 1,
    size: int = 50,
    sort: str = "updated_desc",
) -> tuple[list[dict], int]:
    if source_type and source_type not in SOURCE_TYPES:
        raise BadRequest(f"来源类型不合法：{source_type}", "只能是 1688/own/erp/manual", code="E_PRODUCT_FILTER")
    if status and status not in STATUSES:
        raise BadRequest(f"状态不合法：{status}", "只能是 " + "/".join(STATUSES), code="E_PRODUCT_FILTER")

    where = ["p.workspace_id = ?"]
    params: list[Any] = [workspace_id]
    if source_type:
        where.append("p.source_type = ?")
        params.append(source_type)
    if status:
        where.append("p.status = ?")
        params.append(status)
    if exclude_archived:
        where.append("p.status != 'archived'")
    if category_id:
        where.append("p.category_id = ?")
        params.append(str(category_id))
    if q:
        where.append("(p.title LIKE ? OR p.source_ref LIKE ? OR p.title_en LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
    if ids:
        placeholders = ",".join("?" for _ in ids)
        where.append(f"p.id IN ({placeholders})")
        params.extend(int(i) for i in ids)
    if has_image is True:
        where.append("EXISTS (SELECT 1 FROM media_assets m WHERE m.workspace_id = p.workspace_id AND m.product_id = p.id AND m.kind = 'image')")
    elif has_image is False:
        where.append("NOT EXISTS (SELECT 1 FROM media_assets m WHERE m.workspace_id = p.workspace_id AND m.product_id = p.id AND m.kind = 'image')")

    sql = (
        "SELECT id, workspace_id, source_type, source_ref, title, title_en, category_id, cost_cny, weight_g, "
        "dims_json, status, is_test, created_at, updated_at FROM products p WHERE "
        + " AND ".join(where)
        + " ORDER BY updated_at DESC, id DESC LIMIT 20000"
    )
    rows = db.query(sql, params)
    product_ids = [row["id"] for row in rows]
    fields_map = _fields_map(workspace_id, product_ids)
    image_stats = _image_stats(workspace_id, product_ids)
    variant_stats = _variant_stats(workspace_id, product_ids)
    listing_stats = _listing_stats(workspace_id, product_ids)

    enriched = []
    for row in rows:
        pid = row["id"]
        img = image_stats.get(pid, {})
        view = _public(row, fields_map.get(pid, {}), img.get("count", 0))
        view["thumb_id"] = img.get("thumb")
        stats = variant_stats.get(pid, {})
        view["variant_count"] = int(stats.get("variant_count") or 0)
        view["stock_total"] = int(stats["stock_total"]) if stats.get("stock_total") is not None else None
        view["zero_sku_count"] = int(stats.get("zero_sku_count") or 0)
        lst = listing_stats.get(pid, {})
        view["listing_count"] = int(lst.get("listing_count") or 0)
        view["latest_listing_id"] = lst.get("latest_listing_id")
        view["latest_listing_status"] = lst.get("latest_listing_status")
        view["readiness"] = _readiness(view)
        enriched.append(view)

    if min_completeness is not None:
        enriched = [row for row in enriched if row["completeness"]["score"] >= int(min_completeness)]
    if max_completeness is not None:
        enriched = [row for row in enriched if row["completeness"]["score"] <= int(max_completeness)]
    if attention:
        enriched = [row for row in enriched if not row["readiness"]["ok"] and row["status"] != "archived"]
    if ready_ok:
        enriched = [row for row in enriched if row["status"] != "archived" and row["readiness"]["ok"]]
    if unlisted:
        enriched = [row for row in enriched if row["status"] != "archived" and row["readiness"]["ok"] and not row["listing_count"]]
    if stock_state == "zero":
        enriched = [row for row in enriched if row["variant_count"] > 0 and (row["stock_total"] or 0) <= 0]

    if sort == "score_desc":
        enriched.sort(key=lambda row: (not row["readiness"]["ok"], -row["completeness"]["score"], -row["id"]))
    elif sort == "score_asc":
        enriched.sort(key=lambda row: (row["completeness"]["score"], row["id"]))
    elif sort == "title_asc":
        enriched.sort(key=lambda row: (row["title"] or "", row["id"]))

    total = len(enriched)
    start = (page - 1) * size
    return enriched[start:start + size], total


def summary(workspace_id: str) -> dict:
    rows, _ = list_products(workspace_id=workspace_id, page=1, size=20000)
    by_status: dict[str, int] = {}
    by_source: dict[str, int] = {}
    by_category: dict[str, int] = {}
    scores: list[int] = []
    missing_total = 0
    low_score = 0
    no_image = 0
    archived = 0
    attention = 0
    ready_ok = 0
    unlisted = 0
    missing_products = 0
    for row in rows:
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1
        by_source[row["source_type"]] = by_source.get(row["source_type"], 0) + 1
        category = row.get("category_id") or "未分类"
        by_category[category] = by_category.get(category, 0) + 1
        score = row["completeness"]["score"]
        scores.append(score)
        missing_total += len(row["completeness"]["missing"])
        if score < 60:
            low_score += 1
        if row["image_count"] == 0:
            no_image += 1
        if row["status"] == "archived":
            archived += 1
            continue
        if not row["readiness"]["ok"]:
            attention += 1
        if row["completeness"]["missing"]:
            missing_products += 1
        if row["readiness"]["ok"]:
            ready_ok += 1
            if not row["listing_count"]:
                unlisted += 1
    active_total = len(rows) - archived
    avg = round(sum(scores) / len(scores), 1) if scores else 0
    return {
        "total": len(rows),
        "active_total": active_total,
        "archived": archived,
        "by_status": by_status,
        "by_source": by_source,
        "by_category": by_category,
        "avg_completeness": avg,
        "low_score": low_score,
        "missing_required_total": missing_total,
        "missing_products": missing_products,
        "no_image": no_image,
        "attention": attention,
        "ready_ok": ready_ok,
        "unlisted": unlisted,
        "all_test_data": all(int(row.get("is_test") or 0) == 1 for row in rows) if rows else True,
    }


def get_product(product_id: int, workspace_id: str) -> dict:
    row = db.query_one(
        "SELECT id, workspace_id, source_type, source_ref, title, title_en, detail_url, category_id, cost_cny, weight_g, "
        "dims_json, status, is_test, created_at, updated_at FROM products WHERE id = ? AND workspace_id = ?",
        (product_id, workspace_id),
    )
    if row is None:
        raise NotFound(
            f"商品不存在：#{product_id}",
            "检查商品 ID；或在商品档案列表里重新打开",
            code="E_PRODUCT_NOT_FOUND",
            extra={"product_id": product_id, "workspace_id": workspace_id},
        )
    fields = _fields_map(workspace_id, [product_id]).get(product_id, {})
    image_count = _image_counts(workspace_id, [product_id]).get(product_id, 0)
    public = _public(row, fields, image_count)
    public["fields"] = fields
    public["images"] = db.query(
        "SELECT id, role, local_path, width, height, sha256, phash, sort, created_at FROM product_images "
        "WHERE workspace_id = ? AND product_id = ? ORDER BY sort, id",
        (workspace_id, product_id),
    )
    public["variants"] = db.query(
        "SELECT id, variant_name, merchant_sku, stock, price, promo_price, position, created_at "
        "FROM product_variants WHERE workspace_id = ? AND product_id = ? ORDER BY position, id",
        (workspace_id, product_id),
    )
    public["assets"] = media.list_assets(product_id, workspace_id)
    public["events"] = timeline(product_id, workspace_id, limit=80)
    public["guard"] = guard_check(product_id, workspace_id)
    public["readiness"] = _readiness(public)
    return public


def field_evidence(product_id: int, key: str, workspace_id: str) -> dict:
    """单字段证据：field 行 + 可回查的货源 offer（有 offer_id 时）。"""
    product = get_product(product_id, workspace_id)
    field = (product.get("fields") or {}).get(str(key))
    if not field:
        raise NotFound(f"字段不存在：{key}", "这个商品没有该字段；先补字段或换一个 key", code="E_FIELD_NOT_FOUND")
    evidence = field.get("evidence") or {}
    offer = None
    offer_id = evidence.get("offer_id") if isinstance(evidence, dict) else None
    if offer_id:
        offer = db.query_one(
            "SELECT offer_id, title, source_type, adapter, source_mode, detail_url, price_ladder_json, "
            "moq, stock, freight_json, supplier_id, supplier_name, collected_at, missing_json "
            "FROM sourcing_offers WHERE workspace_id = ? AND offer_id = ?",
            (workspace_id, str(offer_id)),
        )
        if offer:
            offer = dict(offer)
            offer["price_ladder"] = _safe_json_any(offer.pop("price_ladder_json", None), [])
            for column in ("freight_json", "missing_json"):
                offer[column.replace("_json", "")] = _safe_json(offer.pop(column, None))
    return {
        "product_id": product_id,
        "key": str(key),
        "value": field.get("value"),
        "unit": field.get("unit"),
        "source": field.get("source"),
        "confidence": field.get("confidence"),
        "updated_by": field.get("updated_by"),
        "updated_at": field.get("updated_at"),
        "evidence": evidence,
        "offer": offer,
        "display_value": "missing" if field.get("value") in (None, "") else field.get("value"),
    }


def timeline(product_id: int, workspace_id: str, limit: int = 50) -> list[dict]:
    rows = db.query(
        "SELECT id, type, ref_type, ref_id, payload_json, actor, created_at FROM events "
        "WHERE workspace_id = ? AND ref_type = 'product' AND ref_id = ? ORDER BY id DESC LIMIT ?",
        (workspace_id, str(product_id), max(1, min(int(limit), 200))),
    )
    for row in rows:
        try:
            row["payload"] = json.loads(row.pop("payload_json") or "{}")
        except (TypeError, ValueError):
            row["payload"] = {"_raw": row.pop("payload_json", "")}
    return rows


# ---------------------------------------------------------------- 写入

def create_product(payload: dict, *, workspace_id: str, actor: str = "api") -> dict:
    title = (payload.get("title") or "").strip()
    if not title:
        raise BadRequest("商品标题不能为空", "标题是档案必填项；抓不到的货源请先补标题再建档", code="E_PRODUCT_TITLE")
    source_type = str(payload.get("source_type") or "manual")
    if source_type not in SOURCE_TYPES:
        raise BadRequest(f"source_type 不合法：{source_type}", "只能是 1688/own/erp/manual", code="E_PRODUCT_SOURCE")
    status = str(payload.get("status") or "draft")
    _assert_status(status)

    cost_cny = decimal_str(payload.get("cost_cny")) if payload.get("cost_cny") not in (None, "") else None
    weight = weight_g(payload.get("weight_g")) if payload.get("weight_g") not in (None, "") else None
    dims = dims_mm(payload.get("dims"), str(payload.get("dims_unit") or "mm")) if payload.get("dims") else None
    category_id = _clean(payload.get("category_id"))
    category_path = _clean(payload.get("category_path"))
    source_ref = _clean(payload.get("source_ref"))
    fields_input = payload.get("fields") if isinstance(payload.get("fields"), dict) else {}

    now = db.now_iso()
    with db.tx() as conn:
        product_id = db.execute(
            "INSERT INTO products (workspace_id, source_type, source_ref, title, category_id, cost_cny, weight_g, "
            "dims_json, status, is_test, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (
                workspace_id, source_type, source_ref, title, category_id, cost_cny, weight,
                json.dumps(dims, ensure_ascii=False) if dims else None,
                status, now, now,
            ),
            conn=conn,
        )
        field_rows = _build_field_rows(
            title=title,
            category_id=category_id,
            category_path=category_path,
            cost_cny=cost_cny,
            weight_g=weight,
            dims=dims,
            extra=fields_input,
            source="manual",
            confidence=1.0,
        )
        _insert_fields(conn, workspace_id, product_id, field_rows, now)
        events.emit(
            "product.created", "product", product_id,
            {"title": title, "source_type": source_type, "fields": len(field_rows)},
            actor=actor, workspace_id=workspace_id, conn=conn,
        )
    return get_product(product_id, workspace_id)


def update_product(
    product_id: int,
    *,
    patch: dict | None = None,
    fields: dict | None = None,
    note: str = "",
    workspace_id: str,
    actor: str = "api",
) -> dict:
    row = _get_row(product_id, workspace_id)
    patch = patch or {}
    fields = fields or {}
    if not isinstance(patch, dict) or not isinstance(fields, dict):
        raise BadRequest("patch/fields 必须是对象", "形如 {patch:{title:'x'}, fields:{material:'PP'}}", code="E_PRODUCT_PATCH")

    changes: list[dict] = []
    column_updates: dict[str, Any] = {}
    now = db.now_iso()

    column_parsers = {
        "title": lambda value: (_clean(value) or None),
        "category_id": _clean,
        "source_ref": _clean,
        "cost_cny": lambda value: decimal_str(value) if value not in (None, "") else None,
        "weight_g": lambda value: weight_g(value) if value not in (None, "") else None,
        "dims_json": lambda value: json.dumps(dims_mm(value, "mm"), ensure_ascii=False) if value else None,
        "status": lambda value: str(value or "").strip(),
    }
    columns = {
        "title": "title", "category_id": "category_id", "source_ref": "source_ref",
        "cost_cny": "cost_cny", "weight_g": "weight_g", "dims": "dims_json", "status": "status",
    }
    for key, column in columns.items():
        if key not in patch:
            continue
        raw_new = patch[key]
        if key == "title" and not _clean(raw_new):
            raise BadRequest("商品标题不能改成空", "标题是档案必填项；要下架请改 status", code="E_PRODUCT_TITLE")
        if key == "status":
            _assert_status(str(raw_new or ""))
        new_value = column_parsers[column](raw_new)
        old_value = row.get(column)
        if _same(key, old_value, new_value):
            continue
        column_updates[column] = new_value
        changes.append({"key": key, "old": _for_json(old_value), "new": _for_json(new_value), "source": "manual"})

    field_changes: list[dict] = []
    field_rows: list[dict] = []
    for key, value in fields.items():
        key = str(key).strip()
        if not key:
            continue
        new_value = _clean(value) if not isinstance(value, (dict, list)) else json.dumps(value, ensure_ascii=False)
        existing = db.query_one(
            "SELECT value, source, confidence FROM product_fields WHERE workspace_id = ? AND product_id = ? AND key = ?",
            (workspace_id, product_id, key),
        )
        old_value = existing["value"] if existing else None
        if new_value in (None, ""):
            if existing is None:
                continue
            field_changes.append({"key": key, "old": old_value, "new": None, "source": "manual", "deleted": True})
            continue
        if existing and str(existing["value"]) == str(new_value) and existing["source"] == "manual":
            continue
        field_changes.append({"key": key, "old": old_value, "new": new_value, "source": "manual", "deleted": False})
        field_rows.append({"key": key, "value": str(new_value), "source": "manual", "confidence": 1.0})

    if not column_updates and not field_changes:
        return get_product(product_id, workspace_id)

    with db.tx() as conn:
        if column_updates:
            assignments = ", ".join(f"{column} = ?" for column in column_updates)
            db.execute(
                f"UPDATE products SET {assignments}, updated_at = ? WHERE id = ? AND workspace_id = ?",
                list(column_updates.values()) + [now, product_id, workspace_id],
                conn=conn,
            )
        for change in field_changes:
            if change.get("deleted"):
                db.execute(
                    "DELETE FROM product_fields WHERE workspace_id = ? AND product_id = ? AND key = ?",
                    (workspace_id, product_id, change["key"]),
                    conn=conn,
                )
        _upsert_fields(conn, workspace_id, product_id, field_rows, now)

        # 商品列改动同步一份到 product_fields，保证守卫能查到来源
        sync_rows = _sync_column_fields(row, column_updates, now)
        _upsert_fields(conn, workspace_id, product_id, sync_rows, now)

        for change in changes + field_changes:
            events.emit(
                "product.field_changed", "product", product_id,
                {
                    "key": change["key"],
                    "old": change["old"],
                    "new": change["new"],
                    "source": "manual",
                    "note": note or "",
                    "via": actor,
                },
                actor=actor, workspace_id=workspace_id, conn=conn,
            )
    return get_product(product_id, workspace_id)


def batch_status(ids: list[int], status: str, *, workspace_id: str, actor: str = "api") -> dict:
    _assert_status(status)
    if not isinstance(ids, list) or not ids:
        raise BadRequest("ids 必须是非空数组", "形如 {\"ids\":[1,2,3],\"status\":\"ready\"}", code="E_PRODUCT_IDS")
    if len(ids) > 500:
        raise BadRequest("一次最多改 500 个", "分批提交；避免长时间锁库", code="E_PRODUCT_IDS")
    updated = 0
    skipped = 0
    now = db.now_iso()
    with db.tx() as conn:
        for raw_id in ids:
            try:
                product_id = int(raw_id)
            except (TypeError, ValueError):
                skipped += 1
                continue
            row = _get_row(product_id, workspace_id)
            if row["status"] == status:
                skipped += 1
                continue
            db.execute(
                "UPDATE products SET status = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
                (status, now, product_id, workspace_id),
                conn=conn,
            )
            events.emit(
                "product.status_changed", "product", product_id,
                {"old": row["status"], "new": status, "batch": True},
                actor=actor, workspace_id=workspace_id, conn=conn,
            )
            updated += 1
    return {"updated": updated, "skipped": skipped, "status": status}


def attach_media(
    product_id: int,
    *,
    workspace_id: str,
    path: str,
    origin: str,
    license_note: str,
    kind: str = "image",
    actor: str = "api",
) -> dict:
    _get_row(product_id, workspace_id)
    result = media.store_asset(
        workspace_id=workspace_id,
        product_id=product_id,
        path=path,
        origin=origin,
        license_note=license_note,
        kind=kind,
        op="tag",
        prompt=f"manual attach: {path}",
    )
    events.emit(
        "product.media_attached", "product", product_id,
        {
            "asset_id": result["asset"]["id"],
            "origin": origin,
            "kind": kind,
            "deduped": result["deduped"],
            "phash": result["phash"],
        },
        actor=actor, workspace_id=workspace_id,
    )
    return result


def guard_check(product_id: int, workspace_id: str) -> dict:
    _get_row(product_id, workspace_id)
    rows = db.query(
        "SELECT key, value, source, confidence FROM product_fields WHERE workspace_id = ? AND product_id = ?",
        (workspace_id, product_id),
    )
    attrs = {row["key"]: row["value"] for row in rows if row["value"] not in (None, "")}
    result = guard.check("product_attrs", {"product_id": product_id, "attrs": attrs})
    return result


def export_rows(workspace_id: str, **filters: Any) -> list[dict]:
    """按当前筛选条件导出；参数与 list_products 一致，避免“页面筛完、CSV 是全集”。"""
    allowed = {
        "source_type", "status", "q", "has_image", "min_completeness", "max_completeness",
        "category_id", "exclude_archived", "attention", "ready_ok", "unlisted",
        "stock_state", "ids", "sort",
    }
    # False 是有效值：has_image=False 表示“只看缺图”，不能在导出时被当成空值丢掉。
    cleaned = {key: value for key, value in filters.items() if key in allowed and value is not None and value != ""}
    rows, _ = list_products(workspace_id=workspace_id, page=1, size=20000, **cleaned)
    out = []
    for row in rows:
        out.append({
            "id": row["id"],
            "source_type": row["source_type"],
            "source_ref": row["source_ref"] or "",
            "title": row["title"],
            "category_path": row.get("category_path") or "",
            "category_id": row["category_id"] or "",
            "cost_cny": row["cost_cny"] or "",
            "weight_g": row["weight_g"] if row["weight_g"] is not None else "",
            "dims": _dims_text(row.get("dims")),
            "status": row["status"],
            "completeness": row["completeness"]["score"],
            "missing": "、".join(row["completeness"]["missing_labels"]),
            "readiness": row.get("readiness", {}).get("label", ""),
            "image_count": row["image_count"],
            "variant_count": row.get("variant_count", 0),
            "stock_total": row.get("stock_total") if row.get("stock_total") is not None else "",
            "listing_id": row.get("latest_listing_id") or "",
            "is_test": row["is_test"],
            "updated_at": row["updated_at"],
        })
    return out


# ---------------------------------------------------------------- 内部工具

def _public(row: dict, fields: dict[str, dict], image_count: int) -> dict:
    category_path = (fields.get("category_path") or {}).get("value")
    dims = _safe_json(row.get("dims_json"))
    view = {
        "id": row["id"],
        "workspace_id": row["workspace_id"],
        "source_type": row["source_type"],
        "source_ref": row["source_ref"],
        "title": row["title"],
        "title_en": row.get("title_en") if hasattr(row, "get") else None,
        "detail_url": row.get("detail_url") if hasattr(row, "get") else None,
        "category_id": row["category_id"],
        "category_path": category_path,
        "cost_cny": row["cost_cny"],
        "price_min": (fields.get("price_min") or {}).get("value"),
        "price_max": (fields.get("price_max") or {}).get("value"),
        "currency": (fields.get("currency") or {}).get("value"),
        "weight_g": row["weight_g"],
        "dims": dims,
        "dims_json": row.get("dims_json"),
        "status": row["status"],
        "is_test": row["is_test"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "image_count": int(image_count or 0),
        "field_count": len(fields),
    }
    view["completeness"] = templates.evaluate(view, fields, image_count)
    view["missing"] = view["completeness"]["missing"]
    return view


def _fields_map(workspace_id: str, product_ids: list[int]) -> dict[int, dict[str, dict]]:
    if not product_ids:
        return {}
    placeholders = ",".join("?" for _ in product_ids)
    rows = db.query(
        f"SELECT product_id, key, value, unit, source, confidence, updated_by, evidence, updated_at FROM product_fields "
        f"WHERE workspace_id = ? AND product_id IN ({placeholders}) ORDER BY id",
        [workspace_id] + product_ids,
    )
    result: dict[int, dict[str, dict]] = {}
    for row in rows:
        result.setdefault(int(row["product_id"]), {})[row["key"]] = {
            "value": row["value"],
            "unit": row.get("unit"),
            "source": row["source"],
            "confidence": row["confidence"],
            "updated_by": row.get("updated_by"),
            "evidence": _safe_json(row.get("evidence")) if row.get("evidence") else {},
            "updated_at": row["updated_at"],
        }
    return result


def _image_counts(workspace_id: str, product_ids: list[int]) -> dict[int, int]:
    if not product_ids:
        return {}
    placeholders = ",".join("?" for _ in product_ids)
    rows = db.query(
        f"SELECT product_id, COUNT(*) AS n FROM media_assets "
        f"WHERE workspace_id = ? AND kind = 'image' AND product_id IN ({placeholders}) GROUP BY product_id",
        [workspace_id] + product_ids,
    )
    return {int(row["product_id"]): int(row["n"]) for row in rows}


def _image_stats(workspace_id: str, product_ids: list[int]) -> dict[int, dict]:
    """列表用：一次拿到每件商品的图片数与首图 asset_id，避免逐条查详情。"""
    if not product_ids:
        return {}
    placeholders = ",".join("?" for _ in product_ids)
    rows = db.query(
        f"SELECT product_id, COUNT(*) AS n, MIN(id) AS thumb FROM media_assets "
        f"WHERE workspace_id = ? AND kind = 'image' AND product_id IN ({placeholders}) GROUP BY product_id",
        [workspace_id] + product_ids,
    )
    return {
        int(row["product_id"]): {"count": int(row["n"]), "thumb": row.get("thumb")}
        for row in rows
    }


def _variant_stats(workspace_id: str, product_ids: list[int]) -> dict[int, dict]:
    if not product_ids:
        return {}
    placeholders = ",".join("?" for _ in product_ids)
    rows = db.query(
        f"SELECT product_id, COUNT(*) AS n, SUM(stock) AS stock_total, "
        f"SUM(CASE WHEN COALESCE(stock, 0) <= 0 THEN 1 ELSE 0 END) AS zero_sku_count "
        f"FROM product_variants WHERE workspace_id = ? AND product_id IN ({placeholders}) GROUP BY product_id",
        [workspace_id] + product_ids,
    )
    return {
        int(row["product_id"]): {
            "variant_count": int(row["n"]),
            "stock_total": row.get("stock_total"),
            "zero_sku_count": int(row.get("zero_sku_count") or 0),
        }
        for row in rows
    }


def _listing_stats(workspace_id: str, product_ids: list[int]) -> dict[int, dict]:
    if not product_ids:
        return {}
    placeholders = ",".join("?" for _ in product_ids)
    rows = db.query(
        f"SELECT product_id, COUNT(*) AS n, MAX(id) AS latest_id FROM listings "
        f"WHERE workspace_id = ? AND product_id IN ({placeholders}) GROUP BY product_id",
        [workspace_id] + product_ids,
    )
    latest_ids = [int(row["latest_id"]) for row in rows if row.get("latest_id")]
    latest_map: dict[int, dict] = {}
    if latest_ids:
        marks = ",".join("?" for _ in latest_ids)
        for row in db.query(
            f"SELECT id, product_id, status FROM listings WHERE workspace_id = ? AND id IN ({marks})",
            [workspace_id] + latest_ids,
        ):
            latest_map[int(row["id"])] = row
    result: dict[int, dict] = {}
    for row in rows:
        latest = latest_map.get(int(row.get("latest_id") or 0)) or {}
        result[int(row["product_id"])] = {
            "listing_count": int(row["n"]),
            "latest_listing_id": row.get("latest_id"),
            "latest_listing_status": latest.get("status"),
        }
    return result


def _readiness(view: dict) -> dict:
    """档案就绪度：只看可核实项（缺主图 / 缺必填 / 完整度低于 90）。

    status 是人工设置的状态；readiness 用来暴露“状态写着可上架、实际缺料”的档案。
    """
    score = int(view.get("completeness", {}).get("score") or 0)
    image_count = int(view.get("image_count") or 0)
    missing = [str(key) for key in view.get("completeness", {}).get("missing", []) if key != "main_image"]
    issues: list[dict] = []
    if image_count == 0:
        issues.append({"code": "no_image", "label": "缺主图", "level": "bad", "fields": ["main_image"]})
    if missing:
        issues.append({
            "code": "missing_fields",
            "label": f"缺 {len(missing)} 项必填",
            "level": "warn",
            "fields": missing,
        })
    if score < 90 and image_count > 0 and not missing:
        issues.append({"code": "low_score", "label": f"完整度 {score}%", "level": "warn", "fields": []})
    level = "bad" if any(item["level"] == "bad" for item in issues) else ("warn" if issues else "ok")
    return {
        "ok": not issues,
        "level": level,
        "label": issues[0]["label"] if issues else "可上架",
        "detail": "、".join(item["label"] for item in issues) if issues else "必填齐全，有主图",
        "issues": issues,
        "missing": missing,
        "score": score,
    }


def _get_row(product_id: int, workspace_id: str) -> dict:
    row = db.query_one(
        "SELECT id, workspace_id, source_type, source_ref, title, category_id, cost_cny, weight_g, dims_json, "
        "status, is_test, created_at, updated_at FROM products WHERE id = ? AND workspace_id = ?",
        (product_id, workspace_id),
    )
    if row is None:
        raise NotFound(f"商品不存在：#{product_id}", "检查商品 ID 或工作区", code="E_PRODUCT_NOT_FOUND")
    return row


def _build_field_rows(
    *,
    title: str | None,
    category_id: str | None,
    category_path: str | None,
    cost_cny: str | None,
    weight_g: int | None,
    dims: dict | None,
    extra: dict,
    source: str,
    confidence: float,
) -> list[dict]:
    rows: list[dict] = []
    base = {
        "title": title,
        "category_id": category_id,
        "category_path": category_path,
        "cost_cny": cost_cny,
        "weight_g": weight_g,
        "dims": json.dumps(dims, ensure_ascii=False) if dims else None,
    }
    for key, value in base.items():
        if value not in (None, ""):
            rows.append({"key": key, "value": str(value), "source": source, "confidence": confidence})
    for key, value in extra.items():
        if value in (None, "", []):
            continue
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        rows.append({"key": str(key), "value": text, "source": source, "confidence": confidence})
    return rows


def _sync_column_fields(row: dict, column_updates: dict, now: str) -> list[dict]:
    mapping = {
        "title": "title",
        "category_id": "category_id",
        "cost_cny": "cost_cny",
        "weight_g": "weight_g",
        "dims_json": "dims",
        "source_ref": None,
        "status": None,
    }
    rows = []
    for column, value in column_updates.items():
        key = mapping.get(column)
        if not key or value in (None, ""):
            continue
        rows.append({"key": key, "value": str(value), "source": "manual", "confidence": 1.0})
    return rows


def _insert_fields(conn, workspace_id: str, product_id: int, rows: list[dict], now: str) -> None:
    for row in rows:
        db.execute(
            "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (workspace_id, product_id, row["key"], row["value"], row["source"], row["confidence"], now),
            conn=conn,
        )


def _upsert_fields(conn, workspace_id: str, product_id: int, rows: list[dict], now: str) -> None:
    for row in rows:
        existing = db.query_one(
            "SELECT id FROM product_fields WHERE workspace_id = ? AND product_id = ? AND key = ?",
            (workspace_id, product_id, row["key"]),
        )
        if existing:
            db.execute(
                "UPDATE product_fields SET value = ?, source = ?, confidence = ?, updated_at = ? WHERE id = ?",
                (row["value"], row["source"], row["confidence"], now, existing["id"]),
                conn=conn,
            )
        else:
            db.execute(
                "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (workspace_id, product_id, row["key"], row["value"], row["source"], row["confidence"], now),
                conn=conn,
            )


def _safe_json(raw: Any) -> dict:
    value = _safe_json_any(raw, {})
    return value if isinstance(value, dict) else {}


def _safe_json_any(raw: Any, fallback: Any = None) -> Any:
    if raw is None or raw == "":
        return fallback
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return fallback
    return value


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _same(key: str, old: Any, new: Any) -> bool:
    if key == "dims":
        return _normalize_json(old) == _normalize_json(new)
    if key in {"cost_cny", "weight_g"}:
        if old in (None, "") and new in (None, ""):
            return True
        try:
            return Decimal(str(old)) == Decimal(str(new))
        except (InvalidOperation, TypeError, ValueError):
            return str(old) == str(new)
    return (old or None) == (new or None)


def _normalize_json(value: Any) -> dict:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(str(value))
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _for_json(value: Any) -> Any:
    if isinstance(value, (Decimal,)):
        return str(value)
    return value


def _assert_status(status: str) -> None:
    if status not in STATUSES:
        raise BadRequest(
            f"商品状态不合法：{status}",
            "只能是 " + "/".join(STATUSES) + "；draft→enriched→ready→listed→archived",
            code="E_PRODUCT_STATUS",
        )


def _dims_text(dims: Any) -> str:
    if not isinstance(dims, dict) or not dims:
        return ""
    return f"{dims.get('length_mm', '')}×{dims.get('width_mm', '')}×{dims.get('height_mm', '')} mm"
