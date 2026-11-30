"""货盘接入服务：预览（将新增/将更新/冲突）→ 确认后落库。

落库一次做完：products + product_fields（带 source/confidence）+ 图片落本地
+ media_assets/asset_lineage + events。所有写操作带 workspace_id。
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, workspace as ws_mod
from core.errors import AppError, BadRequest, NotFound
from modules.m1_sourcing.adapters import ADAPTERS
from modules.m1_sourcing.adapters.base import RawProduct, SourcingEmpty, clean
from modules.m2_product import media

BASE_KEY_MAP = {
    "title": "title",
    "category_id": "category_id",
    "cost_cny": "cost_cny",
    "weight_g": "weight_g",
    "dims": "dims",
}
LICENSE_DEFAULT = {
    "1688": "1688 供应商图，仅内部档案；上架前需授权确认",
    "own": "自有货盘图，内部档案使用",
    "erp": "ERP 导出图，内部档案使用",
    "generated": "AI 生成测试图，仅本地演示，不可上架",
}


def get_adapter(name: str):
    adapter = ADAPTERS.get(str(name or ""))
    if adapter is None:
        raise BadRequest(
            f"没有这个货源适配器：{name}",
            "可选：" + " / ".join(ADAPTERS.keys()),
            code="E_SRC_NO_ADAPTER",
        )
    return adapter


def list_adapters() -> list[dict]:
    out = []
    for adapter in ADAPTERS.values():
        item = adapter.describe()
        item["ready"] = True
        if adapter.name == "erp":
            item["ready_note"] = "文件模式可用；接口模式等授权"
        if adapter.name == "ali1688":
            item["ready_note"] = "实时抓取需要网络/cookie；无权限时用离线样例"
        if adapter.name == "ali1688_openapi":
            item["ready_note"] = "需要 .env 里的 1688 开放平台凭证；无凭证直接报未配置"
        out.append(item)
    return out


def list_fixtures() -> list[dict]:
    root = settings.ROOT / "data" / "fixtures"
    if not root.exists():
        return []
    items = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".csv", ".xlsx", ".json"}:
            continue
        if path.name.startswith("."):
            continue
        items.append({
            "name": path.name,
            "path": str(path.relative_to(settings.ROOT)),
            "size": path.stat().st_size,
            "adapter": "ali1688" if "ali1688" in path.name else ("erp" if "erp" in path.name else "own_sheet"),
        })
    return items


def search_by_image(adapter_name: str, path: str) -> dict:
    adapter = get_adapter(adapter_name)
    return adapter.search_by_image(path)


# ---------------------------------------------------------------- 预览

def preview(
    adapter_name: str,
    ref: Any,
    *,
    workspace_id: str | None = None,
    overwrite_manual: bool = False,
    limit: int | None = 500,
) -> dict:
    ws = workspace_id or ws_mod.current_workspace()
    adapter = get_adapter(adapter_name)
    raws = adapter.fetch_many(ref)
    if limit:
        raws = raws[: int(limit)]
    if not raws:
        raise SourcingEmpty(
            "这次没解析到任何商品",
            "检查文件是否只有表头、链接是否是商品详情页；抓不到就留空，不拿假数据凑数",
            code="E_SRC_EMPTY",
        )

    existing = _existing(ws, adapter.source_type if adapter.source_type != "1688" else "1688")
    existing_fields = _fields_for(ws, [row["id"] for row in existing.values()]) if existing else {}
    seen_refs: set[str] = set()
    rows: list[dict] = []

    for raw in raws:
        action, reason, diff = _classify(raw, existing.get(raw.source_ref), existing_fields, overwrite_manual, seen_refs)
        seen_refs.add(raw.source_ref)
        rows.append({
            "source_ref": raw.source_ref,
            "title": raw.title,
            "source_type": raw.source_type,
            "category_path": raw.category_path,
            "category_id": raw.category_id,
            "cost_cny": raw.cost_cny,
            "weight_g": raw.weight_g,
            "dims": raw.dims,
            "attrs": raw.attrs,
            "images": len(raw.images),
            "missing": raw.missing,
            "action": action,
            "reason": reason,
            "diff": diff,
        })

    summary = _count_actions(rows)
    summary["images"] = sum(row["images"] for row in rows)
    summary["missing_rows"] = sum(1 for row in rows if row["missing"])
    return {
        "adapter": adapter.describe(),
        "adapter_note": raws[0].adapter_note if raws else "",
        "rows": rows,
        "summary": summary,
        "overwrite_manual": overwrite_manual,
    }


def _classify(
    raw: RawProduct,
    existing_row: dict | None,
    existing_fields: dict[int, dict[str, dict]],
    overwrite_manual: bool,
    seen_refs: set[str],
) -> tuple[str, str, list[dict]]:
    if not clean(raw.title):
        return "reject", "缺标题：抓不到就留空，不用占位标题建档", []
    if raw.source_ref in seen_refs:
        return "conflict", "本批次 source_ref 重复；先合并货源表再导入", []
    if existing_row is None:
        return "create", "", []

    fields = existing_fields.get(int(existing_row["id"]), {}) or {}
    diff: list[dict] = []
    conflicts: list[str] = []

    def add(key: str, old: Any, new: Any, protected: bool) -> None:
        if new in (None, ""):
            return
        if _equal(key, old, new):
            return
        entry = {"key": key, "old": old, "new": new, "source": "import", "manual": protected}
        diff.append(entry)
        if protected:
            conflicts.append(key)

    field_key_map = {"dims": "dims"}
    for key in ("title", "category_id", "cost_cny", "weight_g"):
        if raw_value_by_key(raw, key) is None:
            continue
        field = fields.get(field_key_map.get(key, key)) or {}
        protected = str(field.get("source") or "") in {"manual", "ai"}
        add(key, existing_row.get(key), raw_value_by_key(raw, key), protected)

    if raw.dims:
        field = fields.get("dims") or {}
        protected = str(field.get("source") or "") in {"manual", "ai"}
        add("dims", existing_row.get("dims_json"), json.dumps(raw.dims, ensure_ascii=False), protected)

    if raw.category_path:
        field = fields.get("category_path") or {}
        protected = str(field.get("source") or "") in {"manual", "ai"}
        add("category_path", field.get("value"), raw.category_path, protected)

    for key, value in raw.attrs.items():
        if value in (None, ""):
            continue
        field = fields.get(key) or {}
        protected = str(field.get("source") or "") in {"manual", "ai"}
        add(key, field.get("value"), value, protected)

    if conflicts and not overwrite_manual:
        return "conflict", "这些字段被人工/AI 改过，重新导入会覆盖：" + "、".join(conflicts[:6]), diff
    if not diff:
        return "skip", "与档案一致，没有变化", []
    return "update", "", diff


def raw_value_by_key(raw: RawProduct, key: str) -> Any:
    if key == "title":
        return raw.title
    if key == "category_id":
        return raw.category_id
    if key == "cost_cny":
        return raw.cost_cny
    if key == "weight_g":
        return raw.weight_g
    return None


# ---------------------------------------------------------------- 落库

def commit(
    adapter_name: str,
    ref: Any,
    *,
    workspace_id: str | None = None,
    source_refs: list[str] | None = None,
    overwrite_manual: bool = False,
    limit: int | None = 500,
    actor: str = "api",
) -> dict:
    ws = workspace_id or ws_mod.current_workspace()
    adapter = get_adapter(adapter_name)
    raws = adapter.fetch_many(ref)
    if limit:
        raws = raws[: int(limit)]
    if source_refs:
        wanted = {str(item) for item in source_refs}
        raws = [raw for raw in raws if raw.source_ref in wanted]
    if not raws:
        raise SourcingEmpty("没有要导入的商品", "先预览确认有 create/update 再点导入", code="E_SRC_EMPTY")

    existing = _existing(ws, adapter.source_type)
    existing_fields = _fields_for(ws, [row["id"] for row in existing.values()]) if existing else {}
    seen_refs: set[str] = set()
    result_rows: list[dict] = []
    summary = {"total": 0, "created": 0, "updated": 0, "skipped": 0, "conflicts": 0, "rejected": 0,
               "images_saved": 0, "images_deduped": 0, "images_failed": 0, "changed_fields": 0}

    for raw in raws:
        summary["total"] += 1
        action, reason, diff = _classify(raw, existing.get(raw.source_ref), existing_fields, overwrite_manual, seen_refs)
        seen_refs.add(raw.source_ref)
        if action == "reject":
            summary["rejected"] += 1
            result_rows.append({"source_ref": raw.source_ref, "action": action, "reason": reason})
            continue
        if action == "conflict":
            summary["conflicts"] += 1
            result_rows.append({"source_ref": raw.source_ref, "action": action, "reason": reason, "diff": diff})
            continue
        if action == "skip":
            summary["skipped"] += 1
            result_rows.append({"source_ref": raw.source_ref, "action": action, "reason": reason})
            continue

        if action == "create":
            product_id = _create(raw, ws, actor)
            summary["created"] += 1
        else:
            product_id = int(existing[raw.source_ref]["id"])
            changed = _update(raw, existing[raw.source_ref], diff, ws, actor, overwrite_manual)
            summary["updated"] += 1
            summary["changed_fields"] += changed

        image_info = _store_images(raw, product_id, ws, actor)
        summary["images_saved"] += image_info["saved"]
        summary["images_deduped"] += image_info["deduped"]
        summary["images_failed"] += image_info["failed"]

        events.emit(
            "product.imported", "product", product_id,
            {
                "source_type": raw.source_type,
                "source_ref": raw.source_ref,
                "created": action == "create",
                "changed": [item["key"] for item in diff],
                "images": image_info,
                "missing": raw.missing,
            },
            actor=actor, workspace_id=ws,
        )
        # 后续批次里同一 source_ref 再出现时按已存在处理
        existing[raw.source_ref] = _get_product_stub(product_id, ws)
        existing_fields[product_id] = _fields_for(ws, [product_id]).get(product_id, {})
        result_rows.append({
            "source_ref": raw.source_ref,
            "product_id": product_id,
            "action": action,
            "changed": [item["key"] for item in diff],
            "images": image_info,
            "missing": raw.missing,
        })

    summary["missing_rows"] = sum(1 for row in result_rows if row.get("missing"))
    events.emit(
        "sourcing.imported", "import", adapter.name,
        {"adapter": adapter.name, "summary": summary, "ref": _short_ref(ref)},
        actor=actor, workspace_id=ws,
    )
    return {"summary": summary, "rows": result_rows, "workspace_id": ws}


def _create(raw: RawProduct, ws: str, actor: str) -> int:
    now = db.now_iso()
    with db.tx() as conn:
        product_id = db.execute(
            "INSERT INTO products (workspace_id, source_type, source_ref, title, category_id, cost_cny, weight_g, "
            "dims_json, status, is_test, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'enriched', 1, ?, ?)",
            (
                ws, raw.source_type, raw.source_ref, raw.title, raw.category_id, raw.cost_cny, raw.weight_g,
                json.dumps(raw.dims, ensure_ascii=False) if raw.dims else None, now, now,
            ),
            conn=conn,
        )
        rows = _field_rows(raw)
        for row in rows:
            db.execute(
                "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ws, product_id, row["key"], row["value"], row["source"], row["confidence"], now),
                conn=conn,
            )
        events.emit(
            "product.created", "product", product_id,
            {"title": raw.title, "source_type": raw.source_type, "source_ref": raw.source_ref, "via": "import"},
            actor=actor, workspace_id=ws, conn=conn,
        )
    return product_id


def _update(raw: RawProduct, existing_row: dict, diff: list[dict], ws: str, actor: str, overwrite: bool) -> int:
    now = db.now_iso()
    changes = [item for item in diff if not item["manual"] or overwrite]
    if not changes:
        return 0
    columns: dict[str, Any] = {}
    new_fields: list[dict] = []
    for item in changes:
        key = item["key"]
        new = item["new"]
        if key == "dims":
            columns["dims_json"] = new
            new_fields.append({"key": "dims", "value": str(new), "source": "import", "confidence": _confidence(raw)})
        elif key == "category_path":
            new_fields.append({"key": "category_path", "value": str(new), "source": "import", "confidence": _confidence(raw)})
        elif key in columns:
            columns[key] = new
            new_fields.append({"key": key, "value": str(new), "source": "import", "confidence": _confidence(raw)})
        elif key in {"title", "category_id", "cost_cny", "weight_g"}:
            columns[key] = new
            new_fields.append({"key": key, "value": str(new), "source": "import", "confidence": _confidence(raw)})
        else:
            new_fields.append({"key": key, "value": str(new), "source": "import", "confidence": _confidence(raw)})

    with db.tx() as conn:
        if columns:
            assignments = ", ".join(f"{column} = ?" for column in columns)
            db.execute(
                f"UPDATE products SET {assignments}, updated_at = ? WHERE id = ? AND workspace_id = ?",
                list(columns.values()) + [now, existing_row["id"], ws],
                conn=conn,
            )
        for row in new_fields:
            existing = db.query_one(
                "SELECT id, source FROM product_fields WHERE workspace_id = ? AND product_id = ? AND key = ?",
                (ws, existing_row["id"], row["key"]),
            )
            if existing:
                if str(existing["source"]) in {"manual", "ai"} and not overwrite:
                    continue
                db.execute(
                    "UPDATE product_fields SET value = ?, source = ?, confidence = ?, updated_at = ? WHERE id = ?",
                    (row["value"], row["source"], row["confidence"], now, existing["id"]),
                    conn=conn,
                )
            else:
                db.execute(
                    "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (ws, existing_row["id"], row["key"], row["value"], row["source"], row["confidence"], now),
                    conn=conn,
                )
            events.emit(
                "product.field_changed", "product", existing_row["id"],
                {"key": row["key"], "old": _old_for_key(diff, row["key"]), "new": row["value"], "source": "import"},
                actor=actor, workspace_id=ws, conn=conn,
            )
    return len(new_fields)


def _store_images(raw: RawProduct, product_id: int, ws: str, actor: str) -> dict:
    saved = deduped = failed = 0
    errors: list[dict] = []
    assets: list[dict] = []
    for img in raw.images:
        try:
            result = media.store_asset(
                workspace_id=ws,
                product_id=product_id,
                path=img.path,
                url=img.url,
                origin=img.origin or ("1688" if raw.source_type == "1688" else "own"),
                license_note=img.license_note or LICENSE_DEFAULT.get(raw.source_type, "来源未注明，仅内部档案"),
                kind="image",
                op="import",
                prompt=img.url or img.path or raw.source_ref,
            )
            assets.append({
                "asset": result["asset"],
                "stored_path": result.get("stored_path") or result["asset"].get("path"),
                "phash": result.get("phash"),
                "origin": img.origin,
            })
            if result["deduped"]:
                deduped += 1
            else:
                saved += 1
                events.emit(
                    "product.media_attached", "product", product_id,
                    {"asset_id": result["asset"]["id"], "origin": img.origin, "deduped": False, "phash": result["phash"]},
                    actor=actor, workspace_id=ws,
                )
        except AppError as exc:
            failed += 1
            errors.append({"source": img.url or img.path, "code": exc.code, "message": exc.message})
    return {"saved": saved, "deduped": deduped, "failed": failed, "errors": errors[:6], "assets": assets}


def _field_rows(raw: RawProduct) -> list[dict]:
    confidence = _confidence(raw)
    rows: list[dict] = []

    def add(key: str, value: Any) -> None:
        if value in (None, ""):
            return
        rows.append({"key": key, "value": str(value), "source": "import", "confidence": confidence})

    add("title", raw.title)
    add("category_id", raw.category_id)
    add("category_path", raw.category_path)
    add("cost_cny", raw.cost_cny)
    add("weight_g", raw.weight_g)
    add("dims", json.dumps(raw.dims, ensure_ascii=False) if raw.dims else None)
    add("shipping_from", raw.shipping_from)
    for key, value in raw.attrs.items():
        add(key, value)
    return rows


def _confidence(raw: RawProduct) -> float:
    values = [float(v) for v in raw.attr_confidence.values()] if raw.attr_confidence else []
    if values:
        return max(0.0, min(1.0, sum(values) / len(values)))
    return {"own": 0.98, "erp": 0.95, "1688": 0.80}.get(raw.source_type, 0.9)


# ---------------------------------------------------------------- 查询工具

def _existing(ws: str, source_type: str) -> dict[str, dict]:
    rows = db.query(
        "SELECT id, source_ref, title, category_id, cost_cny, weight_g, dims_json, status, is_test "
        "FROM products WHERE workspace_id = ? AND source_type = ?",
        (ws, source_type),
    )
    return {str(row["source_ref"]): row for row in rows if row["source_ref"]}


def _get_product_stub(product_id: int, ws: str) -> dict:
    return db.query_one(
        "SELECT id, source_ref, title, category_id, cost_cny, weight_g, dims_json, status, is_test "
        "FROM products WHERE id = ? AND workspace_id = ?",
        (product_id, ws),
    ) or {}


def _fields_for(ws: str, product_ids: list[int]) -> dict[int, dict[str, dict]]:
    if not product_ids:
        return {}
    placeholders = ",".join("?" for _ in product_ids)
    rows = db.query(
        f"SELECT product_id, key, value, source FROM product_fields "
        f"WHERE workspace_id = ? AND product_id IN ({placeholders})",
        [ws] + product_ids,
    )
    result: dict[int, dict[str, dict]] = {}
    for row in rows:
        result.setdefault(int(row["product_id"]), {})[row["key"]] = {"value": row["value"], "source": row["source"]}
    return result


def _count_actions(rows: list[dict]) -> dict:
    summary = {"total": len(rows), "create": 0, "update": 0, "skip": 0, "conflict": 0, "reject": 0}
    for row in rows:
        summary[row["action"]] = summary.get(row["action"], 0) + 1
    return summary


def _equal(key: str, old: Any, new: Any) -> bool:
    if key in {"cost_cny", "weight_g"}:
        if old in (None, "", 0) or new in (None, ""):
            return False
        try:
            return Decimal(str(old)) == Decimal(str(new))
        except (InvalidOperation, TypeError, ValueError):
            return str(old) == str(new)
    if key == "dims":
        return _json_value(old) == _json_value(new)
    return str(old or "").strip() == str(new or "").strip()


def _json_value(value: Any) -> dict:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(str(value))
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _old_for_key(diff: list[dict], key: str) -> Any:
    for item in diff:
        if item["key"] == key:
            return item["old"]
    return None


def _short_ref(ref: Any) -> str:
    text = json.dumps(ref, ensure_ascii=False) if not isinstance(ref, str) else ref
    return text[:160]
