"""把 TikTok 商城 PDP 草稿写进商品档案。

一件商品一条 products（source_type=tiktok_shop，source_ref=TikTok 商品 ID），
每个字段单独一行带 source + 证据，图片落本地（外链不进库），变体按 SKU 落库。
重复导入同一商品 ID 不建第二条，直接返回已有档案 ID。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from config import settings
from core import db, events
from core.errors import BadRequest, AppError
from modules.m2_product import media

SOURCE_TYPE = "tiktok_shop"
LICENSE_NOTE = "TikTok Shop 公开商品页；版权归原店铺，未获授权不得直接发布"


def find_existing(workspace_id: str, tiktok_product_id: str) -> dict | None:
    return db.query_one(
        "SELECT id, title, status, updated_at, is_test FROM products "
        "WHERE workspace_id = ? AND source_type = ? AND source_ref = ?",
        (workspace_id, SOURCE_TYPE, str(tiktok_product_id)),
    )


def _save_snapshot(draft: dict) -> str | None:
    """留一份原始解析结果，方便日后核对“档案里的值从哪来”。"""
    try:
        folder = Path(settings.DATA_DIR) / "tts_import"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = db.now_iso().replace(":", "").replace("-", "").replace("+", "_")
        path = folder / f"{draft['product_id']}_{stamp}.json"
        path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)
    except Exception:  # noqa: BLE001 - 快照写不进去不影响建档
        return None


def _insert_fields(conn, workspace_id: str, product_id: int, fields: list[dict], now: str) -> int:
    count = 0
    for row in fields:
        value = row.get("value")
        if value in (None, ""):
            continue
        db.execute(
            "INSERT INTO product_fields (workspace_id, product_id, key, value, unit, source, confidence, "
            "evidence, updated_by, is_test, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
            (
                workspace_id, product_id, row["key"], str(value), row.get("unit"),
                row.get("source") or "tiktok_pdp", float(row.get("confidence") or 1.0),
                row.get("evidence"), "m13_import", now,
            ),
            conn=conn,
        )
        count += 1
    return count


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:  # noqa: BLE001
        return None


def _insert_product_image(workspace_id: str, product_id: int, *, path: str, role: str, sort: int,
                          width: Any, height: Any, phash: str | None) -> bool:
    exists = db.query_one(
        "SELECT 1 AS x FROM product_images WHERE workspace_id = ? AND product_id = ? AND local_path = ?",
        (workspace_id, product_id, path),
    )
    if exists:
        return False
    db.execute(
        "INSERT INTO product_images (workspace_id, product_id, role, local_path, width, height, sha256, phash, "
        "sort, is_test, created_at, source_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
        (
            workspace_id, product_id, role, path,
            int(width) if isinstance(width, int) else None,
            int(height) if isinstance(height, int) else None,
            _sha256(Path(path)), phash, sort, db.now_iso(), None,
        ),
    )
    return True


def _store_image_list(workspace_id: str, product_id: int, items: list[dict], *, role: str,
                      start_sort: int, warnings: list[str]) -> tuple[int, int, int]:
    """逐张下载落本地。单张失败记 warning，不拖垮整次导入。

    返回 (新增张数, 失败张数, 同图去重张数)；同图只留一份，不重复占盘。
    """
    added = failed = deduped = 0
    sort = start_sort
    for index, item in enumerate(items):
        url = item.get("url")
        if not url:
            continue
        try:
            result = media.store_asset(
                workspace_id=workspace_id,
                product_id=product_id,
                url=url,
                origin="tiktok",
                license_note=LICENSE_NOTE,
                kind="image",
                op="tts_import",
                prompt=url,
                is_test=0,
            )
        except AppError as exc:
            failed += 1
            warnings.append(f"第 {index + 1} 张图没落下来：{exc.message}")
            continue
        except Exception as exc:  # noqa: BLE001
            failed += 1
            warnings.append(f"第 {index + 1} 张图没落下来：{type(exc).__name__}")
            continue
        if result.get("deduped"):
            deduped += 1
        role_now = role if index > 0 or role == "detail" else "main"
        if _insert_product_image(
            workspace_id, product_id,
            path=result["stored_path"], role=role_now, sort=sort,
            width=item.get("width"), height=item.get("height"), phash=result.get("phash"),
        ):
            added += 1
        sort += 1
    return added, failed, deduped


def _insert_variants(conn, workspace_id: str, product_id: int, skus: list[dict], now: str) -> int:
    added = 0
    for index, sku in enumerate(skus):
        sku_id = (sku.get("sku_id") or "").strip()
        name = (sku.get("variant_name") or "").strip()
        if not sku_id and not name:
            continue
        exists = db.query_one(
            "SELECT 1 AS x FROM product_variants WHERE workspace_id = ? AND product_id = ? AND merchant_sku = ?",
            (workspace_id, product_id, sku_id),
        ) if sku_id else None
        if exists:
            continue
        stock = sku.get("stock")
        db.execute(
            "INSERT INTO product_variants (workspace_id, product_id, variant_name, merchant_sku, stock, price, "
            "promo_price, position, is_test, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
            (
                workspace_id, product_id, name or None, sku_id or None,
                int(stock) if isinstance(stock, int) else None,
                sku.get("price"), None, index, now,
            ),
            conn=conn,
        )
        added += 1
    return added


def commit(
    draft: dict,
    *,
    workspace_id: str,
    actor: str = "api",
    download_images: bool = True,
    image_limit: int = 9,
    detail_image_limit: int = 6,
) -> dict:
    product_id = draft.get("product_id")
    if not product_id:
        raise BadRequest("草稿缺商品 ID", "先重新读取商品页", code="E_TTS_DRAFT")

    existing = find_existing(workspace_id, str(product_id))
    if existing:
        return {
            "product_id": existing["id"],
            "already": True,
            "created": False,
            "title": existing["title"],
            "images": 0,
            "variants": 0,
            "fields": 0,
            "warnings": [],
            "missing": draft.get("missing") or [],
            "missing_labels": draft.get("missing_labels") or [],
            "message": f"这个商品已经在档案里（#{existing['id']}「{existing['title']}」），不重复建",
        }

    title = (draft.get("title") or "").strip()
    if not title:
        raise BadRequest("页面没给商品标题", "标题是档案必填项；换链接或手填标题后再建", code="E_TTS_TITLE")

    attributes = draft.get("attributes") or {}
    now = db.now_iso()
    warnings: list[str] = []

    with db.tx() as conn:
        new_id = db.execute(
            "INSERT INTO products (workspace_id, source_type, source_ref, title, title_en, description, detail_url, "
            "brand, attributes_json, weight_g, dims_json, status, is_test, tiktok_category_id, unit, "
            "created_at, updated_at, updated_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', 0, ?, '件', ?, ?, ?)",
            (
                workspace_id, SOURCE_TYPE, str(product_id), title, draft.get("title_en") or title,
                draft.get("description"), draft.get("url"), None,
                json.dumps(attributes, ensure_ascii=False),
                draft.get("weight_g"),
                json.dumps(draft["dims"], ensure_ascii=False) if draft.get("dims") else None,
                draft.get("category_leaf_id"),
                now, now, actor,
            ),
            conn=conn,
        )
        field_count = _insert_fields(conn, workspace_id, new_id, draft.get("fields") or [], now)
        variant_count = _insert_variants(conn, workspace_id, new_id, draft.get("skus") or [], now)
        events.emit(
            "product.imported", "product", new_id,
            {"source_type": SOURCE_TYPE, "source_ref": str(product_id), "fields": field_count,
             "skus": variant_count, "from": "tiktok_shop_pdp"},
            actor=actor, workspace_id=workspace_id, conn=conn,
        )

    image_count = failed = deduped = 0
    if download_images:
        image_count, failed, deduped = _store_image_list(
            workspace_id, new_id, (draft.get("images") or [])[:image_limit],
            role="gallery", start_sort=0, warnings=warnings,
        )
        detail_count, detail_failed, detail_deduped = _store_image_list(
            workspace_id, new_id, (draft.get("detail_images") or [])[:detail_image_limit],
            role="detail", start_sort=image_count, warnings=warnings,
        )
        image_count += detail_count
        failed += detail_failed
        deduped += detail_deduped
        if failed:
            warnings.append(f"有 {failed} 张图没落本地：外链过期/防盗链；可在商品详情里重新挂图")
        if deduped:
            warnings.append(f"{deduped} 张图与已有图相同，按「同图只留一份」处理，没重复占盘")
    else:
        warnings.append("按选择跳过了图片下载：档案只有字段，没有本地图")

    snapshot = _save_snapshot(draft)
    return {
        "product_id": new_id,
        "already": False,
        "created": True,
        "title": title,
        "fields": field_count,
        "variants": variant_count,
        "images": image_count,
        "image_failed": failed,
        "image_deduped": deduped,
        "warnings": warnings,
        "missing": draft.get("missing") or [],
        "missing_labels": draft.get("missing_labels") or [],
        "snapshot": snapshot,
        "next": f"/pages/商品详情.html?id={new_id}",
    }
