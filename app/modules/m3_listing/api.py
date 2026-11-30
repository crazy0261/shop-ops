"""W6 v2 接口：/api/v1/m3/listing_*。

- 列表 / 独立编辑 / 预检 / ready / 图片 / 提交 / 同步 / 暂停 / 导出
- 只写沙箱：tiktok_product_id 形如 SBX-TP-*，platform_ref 形如 SBX-P-*；
- 提交前强制复跑 precheck，改库也绕不过；
- 所有状态流转写 listing_events，同时发 core event。
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from config import settings
from core import db, guard, workspace as core_workspace
from core.errors import AppError, BadRequest, NotFound
from modules.m0_core.exporter import write_csv
from modules.m2_product.selection import inputs as sel_inputs
from modules.m2_product.selection import store as sel_store
from modules.m3_listing import categories, copywriter, platform_client, precheck, store

bp = Blueprint("m3_listing", __name__, url_prefix="")


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _ws() -> str:
    return core_workspace.resolve_workspace()


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", '形如 {"listing_id":12}', code="E_BODY")
    return data


def _product(product_id: int, ws: str) -> dict:
    row = db.query_one(
        "SELECT id, title, category_id, cost_cny, weight_g, dims_json, status, is_test, source_type, source_ref "
        "FROM products WHERE id = ? AND workspace_id = ?", (product_id, ws)
    )
    if not row:
        raise NotFound(f"商品不存在：#{product_id}", "刷新商品列表后重选")
    return dict(row)


def _fields(product_id: int, ws: str) -> dict:
    return sel_inputs.load_fields(product_id, ws)


def _field_text(fields: dict, key: str, fallback=None):
    item = fields.get(key) or {}
    value = item.get("value")
    return fallback if value in (None, "") else value


def _bool_field(fields: dict, key: str):
    value = _field_text(fields, key)
    if value in (None, ""):
        return None
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _assets(product_id: int, ws: str) -> list[dict]:
    return db.query(
        "SELECT id, path, kind, is_test FROM media_assets WHERE workspace_id = ? AND product_id = ? "
        "AND kind = 'image' ORDER BY id", (ws, product_id)
    )


def _category_for_product(product: dict, ws: str) -> tuple[dict | None, str | None]:
    key = product.get("category_id")
    if not key:
        return None, "商品档案没有 category_id"
    node = categories.node_for_key(key, ws)
    if node:
        return node, None
    return None, f"category_id={key!r} 不在 tiktok_categories 叶子；先在商品档案映射类目"


def _package_dims(product: dict) -> dict:
    dims, error = sel_inputs.parse_dims(product)
    if not dims:
        return {}
    return {
        "length": str(dims["l"].quantize(Decimal("0.01"))),
        "width": str(dims["w"].quantize(Decimal("0.01"))),
        "height": str(dims["h"].quantize(Decimal("0.01"))),
    } if all(k in dims for k in ("l", "w", "h")) else {}


def _payload_for(product: dict, draft: dict, ws: str, overrides: dict | None = None) -> dict:
    overrides = overrides or {}
    fields = _fields(product["id"], ws)
    node, _ = _category_for_product(product, ws)
    cat_key = overrides.get("category_key") or (node or {}).get("category_key")
    if overrides.get("category_key"):
        node = categories.validate_leaf(overrides["category_key"], ws)
    cat_path = (node or {}).get("path") or (categories.category_for(cat_key) or {}).get("path") or ""
    market = sel_store.get_market_inputs(product["id"], ws)
    price_value = market.get("market_price", {}).get("value")
    if overrides.get("price") is not None:
        price_value = overrides["price"]
    try:
        amount = str(Decimal(str(price_value)).quantize(Decimal("0.01"))) if price_value not in (None, "") else None
    except Exception:
        amount = None
    stock_value = overrides.get("stock", _field_text(fields, "stock", 0))
    try:
        stock = int(float(stock_value or 0))
    except (TypeError, ValueError):
        stock = 0
    sku = str(overrides.get("sku") or _field_text(fields, "sku", f"LOCAL-{product['id']:04d}"))
    assets = [a["id"] for a in _assets(product["id"], ws)]
    if overrides.get("asset_ids") is not None:
        assets = [int(x) for x in overrides["asset_ids"]]
    attrs = dict(overrides.get("attributes") or draft.get("attrs") or {})
    sources = dict(draft.get("attr_sources") or {})
    if overrides.get("attributes") is not None:
        sources = {key: {"source": "manual", "confidence": 1.0} for key in attrs}
    compliance = dict(overrides.get("compliance") or {
        "chemical_free": _bool_field(fields, "compliance_chemical_free"),
        "no_battery": _bool_field(fields, "compliance_no_battery"),
        "no_carcinogen": _bool_field(fields, "compliance_no_carcinogen"),
        "not_dangerous": _bool_field(fields, "compliance_not_dangerous"),
    })
    logistics = {
        "package_weight_g": product.get("weight_g") or 0,
        "package_dims_cm": _package_dims(product),
        "free_shipping": True,
    }
    logistics.update(overrides.get("logistics") or {})
    variants = [{
        "name": "Default",
        "sku": sku,
        "price": {"amount": amount, "currency": "USD"},
        "stock": stock,
    }]
    return {
        "product_id": product["id"],
        "market": "US",
        "lang": "en",
        "title": overrides.get("title") or draft.get("title") or "",
        "bullets": overrides.get("bullets") or draft.get("bullets") or [],
        "description": overrides.get("description") or draft.get("desc") or "",
        "category": {
            "key": cat_key,
            "path": cat_path,
            "category_id": (node or {}).get("tiktok_category_id"),
            "verified": bool((node or {}).get("is_verified")),
        },
        "brand": str(overrides.get("brand") or _field_text(fields, "brand", "No Brand")),
        "keywords": list(overrides.get("keywords") or []),
        "attributes": attrs,
        "attribute_sources": sources,
        "sku": sku,
        "price": {"amount": amount, "currency": "USD", "promo_price": None},
        "stock": stock,
        "variants": variants,
        "asset_ids": assets,
        "images": [],
        "compliance": compliance,
        "compliance_note": ("演示商品：合规项按夹具勾选，非真实检测" if product.get("is_test")
                            else "合规项需供应商确认；未确认不许真实提交"),
        "logistics": logistics,
        "schedule_at": None,
    }


def _guard_payload(product: dict, payload: dict, ws: str) -> dict:
    text_check = guard.check("listing_text", {
        "title": payload["title"], "bullets": payload["bullets"], "desc": payload["description"],
        "keywords": payload.get("keywords") or [], "lang": payload.get("lang") or "en",
        "market": payload.get("market") or "US",
    })
    attr_check = guard.check("product_attrs", {
        "product_id": product["id"], "attrs": payload.get("attributes") or {},
        "sources": payload.get("attribute_sources") or {},
    })
    violations = (text_check.get("violations") or []) + (attr_check.get("violations") or [])
    if violations:
        raise AppError(
            "生成内容被合规闸门拦住：" + "；".join(x.get("message", "") for x in violations),
            "；".join(x.get("fix", "") for x in violations) or "按闸门提示修内容后重试",
            code="E_LISTING_GUARD_BLOCKED",
            extra={"violations": violations, "text_pass": text_check.get("pass"), "attr_pass": attr_check.get("pass")},
        )
    return {"text": text_check, "attrs": attr_check}


def _generate_one(product_id: int, ws: str, overrides: dict | None = None) -> dict:
    product = _product(product_id, ws)
    fields = _fields(product_id, ws)
    market = sel_store.get_market_inputs(product_id, ws)
    draft = copywriter.generate(product, fields, market, market="US", lang="en")
    payload = _payload_for(product, draft, ws, overrides)
    guard_info = _guard_payload(product, payload, ws)
    listing_id = store.create_listing(product, payload, ws, draft_source=draft.get("draft_source") or "rule")
    store.log_event(listing_id, "guard_passed", {
        "guard": {"text": guard_info["text"].get("pass"), "attrs": guard_info["attrs"].get("pass")},
        "draft_source": draft.get("draft_source"),
    }, ws)
    listing = store.get_listing(listing_id, ws)
    listing["draft_source"] = draft.get("draft_source")
    listing["market_inputs"] = {k: v.get("value") for k, v in market.items()}
    listing["guard"] = {"text_pass": guard_info["text"].get("pass"), "attr_pass": guard_info["attrs"].get("pass")}
    listing["category_error"] = _category_for_product(product, ws)[1]
    return listing


# ---------------------------------------------------------------- 列表 / 概览 / 类目

@bp.get("/api/v1/m3/listing_overview")
def listing_overview():
    ws = _ws()
    data = store.overview(ws)
    data["platform"] = platform_client.mode()
    return ok(data)


@bp.get("/api/v1/m3/listing_categories")
def listing_categories():
    ws = _ws()
    categories.ensure_tree(ws)
    return ok({
        "workspace_id": ws,
        "tree": categories.tree(ws),
        "leaves": categories.leaf_categories(ws),
        "note": "类目树来自 category_map 演示骨架；tiktok_category_id 为空时只能走沙箱，真实店需后台核对",
    })


@bp.get("/api/v1/m3/listing_list")
def listing_list():
    ws = _ws()
    status = request.args.get("status")
    keyword = request.args.get("keyword")
    limit = request.args.get("limit", 100)
    try:
        limit = int(limit)
    except (TypeError, ValueError) as exc:
        raise BadRequest("limit 必须是整数", "?limit=50") from exc
    data = store.list_listings(ws, status=status, keyword=keyword, limit=limit)
    return ok(data, {"total": len(data), "workspace_id": ws})


@bp.get("/api/v1/m3/listing_detail")
def listing_detail():
    ws = _ws()
    listing_id = request.args.get("id") or request.args.get("listing_id")
    if not listing_id:
        raise BadRequest("缺少 id", "?id=84")
    listing = store.get_listing(int(listing_id), ws)
    listing["product_assets"] = _assets(listing["product_id"], ws)
    listing["category_node"] = categories.node_for_key(listing.get("category_key"), ws)
    listing["platform"] = platform_client.mode()
    return ok(listing)


@bp.get("/api/v1/m3/listing_events")
def listing_events():
    ws = _ws()
    listing_id = request.args.get("id") or request.args.get("listing_id")
    if not listing_id:
        raise BadRequest("缺少 id", "?id=84")
    return ok(store.list_events(int(listing_id), ws))


@bp.get("/api/v1/m3/tiktok_products")
def tiktok_products():
    return ok(store.list_tiktok_products(_ws()))


# ---------------------------------------------------------------- 生成 / 新建 / 编辑

@bp.post("/api/v1/m3/listing_generate")
@bp.post("/api/v1/m3/listing_create")
def listing_generate():
    ws = _ws()
    body = _body()
    product_id = body.get("product_id")
    if not product_id:
        raise BadRequest("缺少 product_id", "body 形如 {\"product_id\":123}")
    listing = _generate_one(int(product_id), ws, body.get("overrides") or {})
    return ok(listing)


@bp.post("/api/v1/m3/listing_batch_generate")
def listing_batch_generate():
    ws = _ws()
    body = _body()
    ids = body.get("product_ids")
    products = db.query("SELECT id FROM products WHERE workspace_id = ? AND status != 'archived' ORDER BY id", (ws,))
    if ids:
        wanted = [int(x) for x in ids]
        products = [p for p in products if p["id"] in set(wanted)]
    created, blocked = [], []
    for product in products:
        try:
            listing = _generate_one(product["id"], ws)
            created.append({"product_id": product["id"], "listing_id": listing["id"], "title": listing["title"]})
        except AppError as exc:
            blocked.append({"product_id": product["id"], "code": exc.code, "message": exc.message, "hint": exc.hint})
    return ok({"created": len(created), "blocked": len(blocked), "listings": created, "errors": blocked},
              {"workspace_id": ws})


@bp.post("/api/v1/m3/listing_update")
def listing_update():
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", "body 形如 {\"listing_id\":84}")
    listing = store.get_listing(int(listing_id), ws)
    if listing["status"] in {"ready", "submitted", "live"}:
        raise AppError("当前状态不能直接编辑", "先暂停或从草稿副本编辑；ready 后改动必须重跑预检",
                       code="E_LISTING_LOCKED")
    payload = dict(listing.get("payload") or {})
    for key in ("title", "bullets", "description", "brand", "keywords", "compliance", "logistics", "schedule_at"):
        if key in body:
            payload[key] = body[key]
    if "category_key" in body:
        try:
            node = categories.validate_leaf(body["category_key"], ws)
        except ValueError as exc:
            raise BadRequest(str(exc), "从类目树选择叶子；不许手填自由文本", code="E_CATEGORY_INVALID") from exc
        payload["category"] = {"key": node["category_key"], "path": node["path"],
                               "category_id": node.get("tiktok_category_id"), "verified": bool(node.get("is_verified"))}
    if "sku" in body:
        sku = str(body["sku"] or "").strip()
        duplicate = db.query_one(
            "SELECT id FROM listings WHERE workspace_id = ? AND sku = ? AND id != ?", (ws, sku, int(listing_id))
        ) if sku else None
        if duplicate:
            raise BadRequest(f"SKU 已重复：{sku}", "换一个店铺内唯一的 SKU", code="E_SKU_DUPLICATE")
        payload["sku"] = sku
    if "price" in body:
        amount = body["price"]
        if isinstance(amount, dict):
            amount = amount.get("amount")
        try:
            amount = str(Decimal(str(amount)).quantize(Decimal("0.01"))) if amount not in (None, "") else None
        except Exception as exc:
            raise BadRequest(f"价格不是数字：{amount!r}", "填 0.01–500 的 USD 金额") from exc
        payload["price"] = {"amount": amount, "currency": "USD", "promo_price": None}
    if "stock" in body:
        try:
            stock = int(body["stock"])
        except (TypeError, ValueError) as exc:
            raise BadRequest(f"库存不是整数：{body['stock']!r}", "填可售库存 >0") from exc
        payload["stock"] = stock
    if "attributes" in body:
        payload["attributes"] = dict(body["attributes"] or {})
        payload["attribute_sources"] = {k: {"source": "manual", "confidence": 1.0}
                                        for k in payload["attributes"]}
    if "asset_ids" in body:
        ids = [int(x) for x in body["asset_ids"] or []]
        for asset_id in ids:
            if not db.query_one("SELECT id FROM media_assets WHERE id = ? AND workspace_id = ?", (asset_id, ws)):
                raise BadRequest(f"图片素材不存在：#{asset_id}", "刷新素材列表后重选")
        payload["asset_ids"] = ids
        store.upsert_images(int(listing_id), [{"id": i} for i in ids], ws)
    # variants 跟着价格/库存同步一个默认变体
    payload["variants"] = [{"name": body.get("variant_name") or "Default", "sku": payload.get("sku"),
                            "price": payload.get("price"), "stock": payload.get("stock")}]
    readiness = {"ready": False, "pass": False, "missing": [
        {"code": "PRE_NOT_RUN", "field": "precheck", "label": "预检", "fix": "修改后必须重新预检"}],
        "warnings": [], "checks": [], "counts": {"hard": 1, "warn": 0}}
    store.save_payload(int(listing_id), payload, readiness, ws, draft_source="manual")
    # save_payload 已把状态重置为 draft；这里只留编辑事件，避免 draft -> draft 非法流转。
    store.log_event(int(listing_id), "edited", {"fields": sorted(set(body.keys()) - {"listing_id", "id"})}, ws)
    updated = store.get_listing(int(listing_id), ws)
    updated["product_assets"] = _assets(updated["product_id"], ws)
    return ok(updated)


# ---------------------------------------------------------------- 预检 / ready

@bp.post("/api/v1/m3/listing_precheck")
def listing_precheck():
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", "body 形如 {\"listing_id\":84}")
    listing = store.get_listing(int(listing_id), ws)
    if listing["status"] in {"submitted", "live"}:
        raise AppError("已提交/在线的 Listing 不能改预检状态", "先暂停或从草稿副本操作",
                       code="E_LISTING_STATE")
    result = precheck.check(listing, ws)
    store.save_precheck(int(listing_id), result, ws)
    if result.get("ready"):
        store.set_status(int(listing_id), "precheck", "precheck_passed",
                         {"missing": 0, "warn": len(result.get("warnings") or [])}, ws)
    else:
        store.set_status(int(listing_id), "precheck", "precheck_failed",
                         {"missing": result.get("missing") or []}, ws)
    updated = store.get_listing(int(listing_id), ws)
    updated["product_assets"] = _assets(updated["product_id"], ws)
    return ok(updated)


@bp.post("/api/v1/m3/listing_ready")
def listing_ready():
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", "body 形如 {\"listing_id\":84}")
    listing = store.get_listing(int(listing_id), ws)
    if listing["status"] != "precheck":
        raise AppError(f"当前状态 {listing['status']} 不能进 ready", "先跑预检并修完 missing",
                       code="E_LISTING_STATE")
    if not (listing.get("readiness") or {}).get("ready"):
        raise AppError("预检未通过，不能进 ready", "逐条修 missing 后重新预检",
                       code="E_LISTING_PRECHECK_FAILED", extra={"missing": (listing.get("readiness") or {}).get("missing")})
    return ok(store.set_status(int(listing_id), "ready", "ready",
                               {"precheck": "passed", "warning_count": len((listing.get("readiness") or {}).get("warnings") or [])}, ws))


@bp.post("/api/v1/m3/listing_batch_precheck")
def listing_batch_precheck():
    ws = _ws()
    body = _body()
    ids = body.get("listing_ids")
    statuses = body.get("statuses") or ["draft", "precheck", "ready"]
    listings = store.list_listings(ws, limit=300)
    if ids:
        listings = [x for x in listings if x["id"] in {int(i) for i in ids}]
    else:
        listings = [x for x in listings if x["status"] in statuses]
    passed, failed, errors = [], [], []
    for item in listings:
        try:
            result = precheck.check(item, ws)
            store.save_precheck(item["id"], result, ws)
            store.set_status(item["id"], "precheck", "precheck_passed" if result.get("ready") else "precheck_failed",
                             {"missing": len(result.get("missing") or []), "warn": len(result.get("warnings") or [])}, ws)
            (passed if result.get("ready") else failed).append({
                "listing_id": item["id"], "title": item.get("title"),
                "missing": result.get("missing") or [], "warnings": result.get("warnings") or [],
            })
        except AppError as exc:
            errors.append({"listing_id": item["id"], "code": exc.code, "message": exc.message, "hint": exc.hint})
    return ok({"passed": len(passed), "failed": len(failed), "errors": len(errors),
               "passed_items": passed, "failed_items": failed, "error_items": errors},
              {"workspace_id": ws})


@bp.post("/api/v1/m3/listing_batch_ready")
def listing_batch_ready():
    ws = _ws()
    body = _body()
    ids = body.get("listing_ids")
    listings = store.list_listings(ws, status="precheck", limit=300)
    if ids:
        listings = [x for x in listings if x["id"] in {int(i) for i in ids}]
    ready, skipped = [], []
    for item in listings:
        if (item.get("readiness") or {}).get("ready"):
            store.set_status(item["id"], "ready", "ready", {"precheck": "passed"}, ws)
            ready.append(item["id"])
        else:
            skipped.append({"listing_id": item["id"], "missing": (item.get("readiness") or {}).get("missing") or []})
    return ok({"ready": len(ready), "skipped": len(skipped), "ids": ready, "skipped_items": skipped})


# ---------------------------------------------------------------- 图片

@bp.post("/api/v1/m3/listing_images_upload")
@bp.post("/api/v1/m3/listing_images")
def listing_images_upload():
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", "body 形如 {\"listing_id\":84}")
    listing = store.get_listing(int(listing_id), ws)
    if listing["status"] in {"submitted", "live"}:
        raise AppError("已提交/在线的 Listing 不能改图片", "先暂停或从草稿副本操作", code="E_LISTING_STATE")
    asset_ids = body.get("asset_ids") or (listing.get("payload") or {}).get("asset_ids") or []
    if not asset_ids:
        raise AppError("没有图片素材", "先从商品素材库选图", code="E_LISTING_NO_IMAGE")
    assets = []
    for asset_id in asset_ids:
        asset = db.query_one("SELECT id, path FROM media_assets WHERE id = ? AND workspace_id = ?", (int(asset_id), ws))
        if not asset:
            raise BadRequest(f"图片素材不存在：#{asset_id}", "刷新素材列表后重选", code="E_LISTING_ASSET_NOT_FOUND")
        assets.append(dict(asset))
    store.upsert_images(int(listing_id), assets, ws)
    uploaded, failed = [], []
    for asset in assets:
        try:
            info = platform_client.upload_image(asset["path"])
            store.mark_image(int(listing_id), asset["id"], info["platform_uri"], "uploaded", None, ws)
            uploaded.append({"asset_id": asset["id"], **info})
        except AppError as exc:
            store.mark_image(int(listing_id), asset["id"], None, "failed", exc.code, ws)
            failed.append({"asset_id": asset["id"], "code": exc.code, "message": exc.message, "hint": exc.hint})
    if failed:
        store.log_event(int(listing_id), "images_failed", {"failed": failed}, ws)
        raise AppError(f"{len(failed)} 张图片上传失败：" + failed[0]["message"],
                       failed[0]["hint"], code=failed[0]["code"], extra={"failed": failed, "uploaded": uploaded})
    store.log_event(int(listing_id), "images_uploaded", {"count": len(uploaded), "uris": [x["platform_uri"] for x in uploaded]}, ws)
    return ok({"uploaded": len(uploaded), "failed": 0, "images": store.list_images(int(listing_id), ws)})


# ---------------------------------------------------------------- 提交 / 同步 / 暂停

def _submit_one(listing_id: int, ws: str) -> dict:
    listing = store.get_listing(listing_id, ws)
    if listing["status"] != "ready":
        raise AppError(f"当前状态 {listing['status']} 不能提交", "先预检并进 ready；未 ready 不许提交",
                       code="E_LISTING_STATE")
    fresh = precheck.check(listing, ws)
    store.save_precheck(listing_id, fresh, ws)
    if not fresh.get("ready"):
        store.log_event(listing_id, "precheck_failed", {"stage": "submit_recheck", "missing": fresh.get("missing")}, ws)
        raise AppError("提交前复检未通过", "逐条修 missing 后重新预检；改库绕不过",
                       code="E_LISTING_PRECHECK_FAILED", extra={"missing": fresh.get("missing")})
    images = store.list_images(listing_id, ws)
    platform_images = [img for img in images if img.get("platform_uri")]
    if not platform_images:
        raise AppError("没有已上传的平台图片 URI", "先上传图片拿 platform_uri，再提交",
                       code="E_LISTING_NO_IMAGE")
    payload = dict(listing.get("payload") or {})
    payload["images"] = [img["platform_uri"] for img in platform_images]
    payload["asset_ids"] = [img["asset_id"] for img in platform_images]
    payload["category"] = dict(payload.get("category") or {})
    payload["category"]["category_id"] = (fresh.get("category") or {}).get("tiktok_category_id")
    payload["category_path"] = (fresh.get("category") or {}).get("path") or payload["category"].get("path") or ""
    try:
        result = platform_client.create_product(payload)
    except AppError as exc:
        store.record_submission(listing_id, None, "failed", payload, exc.code, exc.message, exc.hint, ws)
        store.log_event(listing_id, "submit_failed", {"code": exc.code, "message": exc.message}, ws)
        raise
    store.record_submission(listing_id, result["platform_ref"], "submitted", payload, workspace_id=ws)
    store.set_status(listing_id, "submitted", "submitted",
                     {"platform_ref": result["platform_ref"], "mode": "sandbox", "image_count": len(platform_images)}, ws)
    db.execute("UPDATE listings SET platform_ref = ?, payload_json = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
               (result["platform_ref"], json.dumps(payload, ensure_ascii=False, default=str), db.now_iso(), ws, listing_id))
    return store.get_listing(listing_id, ws)


@bp.post("/api/v1/m3/listing_submit")
@bp.post("/api/v1/m3/listing_batch_submit")
def listing_submit():
    ws = _ws()
    body = _body()
    single = body.get("listing_id") or body.get("id")
    ids = body.get("listing_ids")
    if single:
        return ok(_submit_one(int(single), ws))
    listings = store.list_listings(ws, status="ready", limit=300)
    if ids:
        wanted = {int(i) for i in ids}
        listings = [x for x in listings if x["id"] in wanted]
    if not listings:
        raise AppError("没有可提交的 ready Listing", "先跑预检、进 ready，再提交", code="E_NOT_READY")
    submitted, failed = [], []
    for item in listings:
        try:
            result = _submit_one(item["id"], ws)
            submitted.append({"listing_id": item["id"], "platform_ref": result.get("platform_ref")})
        except AppError as exc:
            failed.append({"listing_id": item["id"], "code": exc.code, "message": exc.message, "hint": exc.hint,
                           "extra": exc.extra})
    if not submitted and failed:
        first = failed[0]
        raise AppError(first["message"], first["hint"], code=first["code"], extra={"failed": failed})
    return ok({"submitted": len(submitted), "failed": len(failed), "items": submitted, "errors": failed},
              {"workspace_id": ws})


def _sync_one(listing_id: int, ws: str) -> dict:
    listing = store.get_listing(listing_id, ws)
    if listing["status"] != "submitted":
        raise AppError(f"当前状态 {listing['status']} 不能同步", "只有 submitted 才能同步状态",
                       code="E_LISTING_STATE")
    ref = listing.get("platform_ref")
    if not ref:
        raise AppError("没有 platform_ref", "先提交再同步", code="E_PLATFORM_NO_REF")
    result = platform_client.get_status(ref)
    if result.get("status") == "LIVE":
        tiktok_id = "SBX-TP-" + hashlib.sha256(f"{ref}:{listing_id}".encode()).hexdigest()[:12]
        db.execute("UPDATE listings SET tiktok_product_id = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
                   (tiktok_id, db.now_iso(), ws, listing_id))
        store.set_status(listing_id, "live", "live", {"platform_ref": ref, "tiktok_product_id": tiktok_id}, ws)
        live = store.get_listing(listing_id, ws)
        store.upsert_tiktok_product(live, tiktok_id, ref, ws)
        return store.get_listing(listing_id, ws)
    store.set_status(listing_id, "rejected", "rejected",
                     {"platform_ref": ref, "reason": result.get("reason")}, ws)
    return store.get_listing(listing_id, ws)


@bp.post("/api/v1/m3/listing_sync")
@bp.post("/api/v1/m3/listing_batch_sync")
def listing_sync():
    ws = _ws()
    body = _body()
    single = body.get("listing_id") or body.get("id")
    ids = body.get("listing_ids")
    if single:
        return ok(_sync_one(int(single), ws))
    listings = store.list_listings(ws, status="submitted", limit=300)
    if ids:
        wanted = {int(i) for i in ids}
        listings = [x for x in listings if x["id"] in wanted]
    if not listings:
        raise AppError("没有可同步的 submitted Listing", "先提交 Listing", code="E_NOT_SUBMITTED")
    synced, failed = [], []
    for item in listings:
        try:
            result = _sync_one(item["id"], ws)
            synced.append({"listing_id": item["id"], "status": result["status"],
                           "tiktok_product_id": result.get("tiktok_product_id")})
        except AppError as exc:
            failed.append({"listing_id": item["id"], "code": exc.code, "message": exc.message, "hint": exc.hint})
    return ok({"synced": len(synced), "failed": len(failed), "items": synced, "errors": failed})


@bp.post("/api/v1/m3/listing_pause")
def listing_pause():
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", "body 形如 {\"listing_id\":84}")
    return ok(store.set_status(int(listing_id), "paused", "paused", {"reason": body.get("reason") or "手动暂停"}, ws))


@bp.post("/api/v1/m3/listing_status")
def listing_status():
    ws = _ws()
    body = _body()
    target = body.get("target")
    if target not in {"draft", "ready", "paused"}:
        raise BadRequest(f"target 不支持：{target}", "只支持 draft / ready / paused")
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", "body 形如 {\"listing_id\":84,\"target\":\"paused\"}")
    listing = store.get_listing(int(listing_id), ws)
    if target == "ready" and not (listing.get("readiness") or {}).get("ready"):
        raise AppError("预检未通过，不能 ready", "先逐条修 missing", code="E_LISTING_PRECHECK_FAILED")
    event = {"draft": "moved_to_draft", "ready": "ready", "paused": "paused"}[target]
    return ok(store.set_status(int(listing_id), target, event, {"manual": True}, ws))


# ---------------------------------------------------------------- 发布队列（简单版：确认入队 → 逐条上传）

QUEUE_LABEL = {
    "draft": ("待修", "fix"), "precheck": ("待修", "fix"),
    "ready": ("排队中", "queue"), "queued": ("排队中", "queue"),
    "filled": ("上传中", "run"), "submitted": ("上传中", "run"),
    "live": ("已上架", "ok"),
    "rejected": ("被拒", "bad"), "failed": ("失败", "bad"),
    "paused": ("已暂停", "idle"),
}
QUEUE_VISIBLE = ("ready", "queued", "filled", "submitted", "live", "rejected", "failed", "paused")


def _queue_row(row: dict) -> dict:
    payload = json.loads(row.get("payload_json") or "{}") if row.get("payload_json") else {}
    readiness = json.loads(row.get("readiness_json") or "{}") if row.get("readiness_json") else {}
    label, tone = QUEUE_LABEL.get(row["status"], (row["status"], ""))
    price = (payload.get("price") or {}).get("amount")
    asset_ids = payload.get("asset_ids") or []
    return {
        "id": row["id"],
        "product_id": row["product_id"],
        "product_title": row.get("product_title") or "",
        "title": row.get("title") or payload.get("title") or "",
        "sku": row.get("sku") or payload.get("sku") or "",
        "price": price,
        "currency": (payload.get("price") or {}).get("currency") or "USD",
        "status": row["status"],
        "status_label": label,
        "tone": tone,
        "thumb_asset_id": int(asset_ids[0]) if asset_ids else None,
        "missing": len(readiness.get("missing") or []),
        "tiktok_product_id": row.get("tiktok_product_id"),
        "platform_ref": row.get("platform_ref"),
        "updated_at": row.get("updated_at"),
    }


def _queue_row_of(listing: dict) -> dict:
    return _queue_row({
        "id": listing["id"], "product_id": listing["product_id"], "title": listing.get("title"),
        "sku": listing.get("sku"), "status": listing["status"],
        "payload_json": json.dumps(listing.get("payload") or {}),
        "readiness_json": json.dumps(listing.get("readiness") or {}),
        "tiktok_product_id": listing.get("tiktok_product_id"),
        "platform_ref": listing.get("platform_ref"), "updated_at": listing.get("updated_at"),
        "product_title": (listing.get("product") or {}).get("title"),
    })


def _queue_rows(ws: str) -> list[dict]:
    rows = db.query(
        "SELECT l.id, l.product_id, l.title, l.sku, l.status, l.payload_json, l.readiness_json, "
        "       l.tiktok_product_id, l.platform_ref, l.updated_at, p.title AS product_title "
        "FROM listings l LEFT JOIN products p ON p.workspace_id = l.workspace_id AND p.id = l.product_id "
        "WHERE l.workspace_id = ? AND l.status IN (%s) "
        "ORDER BY CASE l.status WHEN 'ready' THEN 0 WHEN 'queued' THEN 1 WHEN 'submitted' THEN 2 "
        "         WHEN 'filled' THEN 3 WHEN 'live' THEN 4 ELSE 5 END, l.id ASC"
        % ",".join("?" for _ in QUEUE_VISIBLE),
        (ws, *QUEUE_VISIBLE),
    )
    return [_queue_row(dict(r)) for r in rows]


def _queue_counts(ws: str) -> dict:
    rows = db.query(
        "SELECT status, COUNT(*) AS n FROM listings WHERE workspace_id = ? AND status IN (%s) GROUP BY status"
        % ",".join("?" for _ in QUEUE_VISIBLE),
        (ws, *QUEUE_VISIBLE),
    )
    by = {r["status"]: int(r["n"]) for r in rows}
    return {
        "queue": by.get("ready", 0) + by.get("queued", 0),
        "running": by.get("submitted", 0) + by.get("filled", 0),
        "live": by.get("live", 0),
        "problem": by.get("rejected", 0) + by.get("failed", 0) + by.get("paused", 0),
        "total": sum(by.values()),
        "by_status": by,
    }


def _queue_upload_images(listing: dict, ws: str) -> int:
    """队列入队后图片还没平台 URI 的，这里补传；返回本次新传张数。"""
    images = store.list_images(listing["id"], ws)
    if any(img.get("platform_uri") for img in images):
        return 0
    asset_ids = [int(a) for a in (listing.get("payload") or {}).get("asset_ids") or []]
    if not asset_ids:
        raise AppError("没有图片素材", "回商品档案补主图后再确认", code="E_LISTING_NO_IMAGE")
    assets = []
    for asset_id in asset_ids:
        asset = db.query_one("SELECT id, path FROM media_assets WHERE id = ? AND workspace_id = ?", (asset_id, ws))
        if not asset:
            raise BadRequest(f"图片素材不存在：#{asset_id}", "回商品档案重选素材", code="E_LISTING_ASSET_NOT_FOUND")
        assets.append(dict(asset))
    store.upsert_images(listing["id"], assets, ws)
    uploaded = 0
    for asset in assets:
        info = platform_client.upload_image(asset["path"])
        store.mark_image(listing["id"], asset["id"], info["platform_uri"], "uploaded", None, ws)
        uploaded += 1
    store.log_event(listing["id"], "images_uploaded", {"count": uploaded, "by": "queue"}, ws)
    return uploaded


@bp.get("/api/v1/m3/publish_queue")
def publish_queue():
    ws = _ws()
    rows = _queue_rows(ws)
    return ok(rows, {"workspace_id": ws, "counts": _queue_counts(ws), "platform": platform_client.mode()})


@bp.post("/api/v1/m3/publish_queue_approve")
def publish_queue_approve():
    """商品档案点「确认并加入发布队列」：生成/复用 Listing、跑预检，过了就排进队列。"""
    ws = _ws()
    body = _body()
    product_id = body.get("product_id")
    if not product_id:
        raise BadRequest("缺少 product_id", 'body 形如 {"product_id":149}', code="E_BODY")
    product = _product(int(product_id), ws)
    if product.get("status") == "archived":
        raise AppError("已归档商品不能加入队列", "先在商品档案恢复该商品", code="E_PRODUCT_ARCHIVED")

    latest = db.query_one(
        "SELECT id, status FROM listings WHERE workspace_id = ? AND product_id = ? ORDER BY id DESC LIMIT 1",
        (ws, int(product_id)),
    )
    if latest and latest["status"] in {"live", "submitted", "filled", "queued"}:
        listing = store.get_listing(int(latest["id"]), ws)
        return ok({"already": True, "blocked": False, "missing": [], "listing": listing,
                   "queue": _queue_row_of(listing)}, {"workspace_id": ws})

    try:
        if latest and latest["status"] in {"draft", "precheck", "ready"}:
            listing = store.get_listing(int(latest["id"]), ws)
        else:
            listing = _generate_one(int(product_id), ws, body.get("overrides") or {})
    except AppError as exc:
        # 生成阶段就被合规闸门/字段闸门拦住：当作「还差什么」返回，不抛技术报错
        return ok({"already": False, "blocked": True,
                   "missing": [{"code": exc.code, "label": exc.message, "fix": exc.hint}],
                   "listing": None}, {"workspace_id": ws})

    result = precheck.check(listing, ws)
    store.save_precheck(listing["id"], result, ws)
    if listing["status"] in {"draft", "ready"}:
        store.set_status(listing["id"], "precheck", "queue_check", {"ready": bool(result.get("ready"))}, ws)
    else:
        store.log_event(listing["id"], "queue_check", {"ready": bool(result.get("ready"))}, ws)

    if not result.get("ready"):
        fresh = store.get_listing(listing["id"], ws)
        return ok({"already": False, "blocked": True, "missing": (result.get("missing") or [])[:8],
                   "listing": fresh}, {"workspace_id": ws})

    updated = store.set_status(listing["id"], "ready", "queued", {"source": "商品档案确认"}, ws)
    return ok({"already": False, "blocked": False, "missing": [], "listing": updated}, {"workspace_id": ws})


def _queue_pick_next(ws: str) -> dict | None:
    for status in ("submitted", "filled", "ready", "queued"):
        row = db.query_one(
            "SELECT id FROM listings WHERE workspace_id = ? AND status = ? ORDER BY id ASC LIMIT 1", (ws, status)
        )
        if row:
            return store.get_listing(int(row["id"]), ws)
    return None


@bp.post("/api/v1/m3/publish_queue_step")
def publish_queue_step():
    """传一条：已提交的先同步，其次按入队顺序提交下一条。沙箱会自动走到 live。"""
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    listing = store.get_listing(int(listing_id), ws) if listing_id else _queue_pick_next(ws)
    if not listing:
        return ok({"done": False, "empty": True, "remaining": 0}, {"counts": _queue_counts(ws)})

    if listing["status"] in {"submitted", "filled"}:
        done = _sync_one(listing["id"], ws)
    else:
        if listing["status"] not in {"ready", "queued"}:
            raise AppError(f"当前状态 {listing['status']} 不在队列里", "先回商品档案确认入队",
                           code="E_LISTING_STATE")
        fresh = precheck.check(listing, ws)
        store.save_precheck(listing["id"], fresh, ws)
        if not fresh.get("ready"):
            store.log_event(listing["id"], "queue_blocked", {"missing": fresh.get("missing")}, ws)
            store.set_status(listing["id"], "paused", "queue_blocked",
                             {"missing": (fresh.get("missing") or [])[:6], "reason": "上传前复检未通过"}, ws)
            blocked = store.get_listing(listing["id"], ws)
            counts = _queue_counts(ws)
            labels = "、".join(str(x.get("label") or x.get("code")) for x in (fresh.get("missing") or [])[:4])
            return ok({"done": False, "blocked": True, "empty": False,
                       "missing": (fresh.get("missing") or [])[:6],
                       "listing": _queue_row_of(blocked),
                       "message": f"预检没过，退回商品档案：{labels}",
                       "remaining": counts["queue"] + counts["running"]}, {"counts": counts})
        if listing["status"] == "queued":
            store.set_status(listing["id"], "ready", "queue_resume", {"source": "publish_queue_step"}, ws)
        _queue_upload_images(listing, ws)
        done = _submit_one(listing["id"], ws)
        if platform_client.mode().get("mode") == "sandbox":
            done = _sync_one(listing["id"], ws)

    counts = _queue_counts(ws)
    return ok({"done": True, "blocked": False, "empty": False, "listing": _queue_row_of(done),
               "remaining": counts["queue"] + counts["running"]}, {"counts": counts})


@bp.post("/api/v1/m3/publish_queue_remove")
def publish_queue_remove():
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", 'body 形如 {"listing_id":117}', code="E_BODY")
    listing = store.get_listing(int(listing_id), ws)
    if listing["status"] not in {"ready", "queued"}:
        raise AppError("只有排队中的才能移出队列", "已提交/已上架的不能这样撤", code="E_LISTING_STATE")
    updated = store.set_status(int(listing_id), "paused", "queue_removed",
                               {"reason": body.get("reason") or "手动移出发布队列"}, ws)
    return ok({"listing": updated, "counts": _queue_counts(ws)})


@bp.post("/api/v1/m3/publish_queue_retry")
def publish_queue_retry():
    """被拒 / 已暂停 / 待修的重新过一遍预检，能过就回队列。"""
    ws = _ws()
    body = _body()
    listing_id = body.get("listing_id") or body.get("id")
    if not listing_id:
        raise BadRequest("缺少 listing_id", 'body 形如 {"listing_id":117}', code="E_BODY")
    listing = store.get_listing(int(listing_id), ws)
    if listing["status"] == "rejected":
        store.set_status(int(listing_id), "draft", "queue_retry", {"from": "rejected"}, ws)
        listing = store.get_listing(int(listing_id), ws)
    elif listing["status"] not in {"paused", "draft", "precheck"}:
        raise AppError(f"当前状态 {listing['status']} 不能重试", "排队中/已上架的不需要重试", code="E_LISTING_STATE")

    result = precheck.check(listing, ws)
    store.save_precheck(listing["id"], result, ws)
    if listing["status"] in {"draft"}:
        store.set_status(listing["id"], "precheck", "queue_check", {"ready": bool(result.get("ready"))}, ws)
    if not result.get("ready"):
        return ok({"blocked": True, "missing": (result.get("missing") or [])[:8],
                   "listing": store.get_listing(listing["id"], ws)})
    updated = store.set_status(listing["id"], "ready", "queue_retry_ready", {"source": "重试"}, ws)
    return ok({"blocked": False, "missing": [], "listing": updated, "counts": _queue_counts(ws)})


# ---------------------------------------------------------------- 导出 / 图片预览

@bp.get("/api/v1/m3/listing_export")
def listing_export():
    ws = _ws()
    rows = store.list_listings(ws, limit=300)
    columns = [
        ("Listing ID", "id"), ("商品", "product_title"), ("标题", "title"), ("SKU", "sku"),
        ("状态", "status"), ("状态标签", "status_label"), ("价格", "price"), ("库存", "stock"),
        ("图片数", "image_count"), ("预检通过", "readiness_ready"), ("缺项数", "missing_count"),
        ("类目路径", "category_path"), ("平台引用", "platform_ref"), ("TikTok 商品ID", "tiktok_product_id"),
        ("版本", "version"), ("更新时间", "updated_at"),
    ]
    info = write_csv(f"W6v2_TikTok上架_{ws}", columns, rows)
    db.execute("INSERT INTO listing_events (workspace_id, listing_id, event, detail, payload_json, is_test, created_at) "
               "VALUES (?, 0, 'csv_export', ?, ?, 1, ?)",
               (ws, json.dumps({"rows": info["rows"], "name": info["name"]}, ensure_ascii=False),
                json.dumps({"rows": info["rows"], "name": info["name"]}, ensure_ascii=False), db.now_iso()))
    return ok(info)


@bp.get("/api/v1/m3/asset_preview")
def asset_preview():
    ws = _ws()
    asset_id = request.args.get("id")
    if not asset_id:
        raise BadRequest("缺少 id", "?id=media_asset_id")
    row = db.query_one("SELECT path FROM media_assets WHERE id = ? AND workspace_id = ?", (int(asset_id), ws))
    if not row or not Path(row["path"]).exists():
        raise NotFound(f"素材不存在：#{asset_id}", "刷新列表后重选")
    return send_file(row["path"])


@bp.errorhandler(AppError)
def handle_app_error(exc: AppError):
    return jsonify(exc.payload()), exc.http_status
