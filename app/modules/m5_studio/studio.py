"""商品图片工作台（ch10）：底图一生一次 / 商品×账号风格线程 / 图批 / 六项 QA / 图组 / 导出。

模型只走 `core.llm.run("image.gen"/"image.edit")`，提示词先过 `core/guard.check`；
mock 输出只登记 `mock://`，绝不冒充真实图片，也不允许进 ready。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, guard, llm
from core.errors import AppError, BadRequest, NotFound
from core.workspace import resolve_workspace
from modules.m0_core.exporter import write_csv
from modules.m4_image import media, phash, templates

QA_KEYS = ("subject_ok", "ratio_ok", "text_ok", "material_ok", "compliance_ok", "product_match")
QA_LABELS = {
    "subject_ok": "主体正确", "ratio_ok": "尺寸比例", "text_ok": "文字无错",
    "material_ok": "材质可信", "compliance_ok": "合规无违禁", "product_match": "与商品一致",
}
ASSET_STATUSES = ("source", "draft", "qa_pending", "qa_passed", "qa_failed", "ready", "published", "archived")
RATIOS = {"1:1": (1080, 1080), "4:5": (864, 1080), "9:16": (1080, 1920)}


class BaseUsed(AppError):
    code = "E_BASE_USED"
    http_status = 409


class ThreadStale(AppError):
    code = "E_THREAD_STALE"
    http_status = 409


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: Any, default: Any = None):
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _fmt_dims(value: str | None) -> str:
    if not value:
        return ""
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return str(value)
    if isinstance(data, dict):
        pairs = [("length_mm", "长"), ("width_mm", "宽"), ("height_mm", "高")]
        parts = [f"{label} {data[key]}" for key, label in pairs if data.get(key) is not None]
        if parts:
            return " × ".join(parts) + " mm"
    return str(value)


def _product_fields(ws: str, product_id: int) -> dict[str, dict]:
    rows = db.query(
        "SELECT key, value, source, confidence FROM product_fields WHERE workspace_id = ? AND product_id = ?",
        (ws, int(product_id)),
    )
    return {r["key"]: r for r in rows}


def _product_attrs(ws: str, product: dict) -> dict[str, dict]:
    fields = _product_fields(ws, int(product["id"]))
    attrs = templates.canonical_attrs(fields, product)
    if "dimension" not in attrs:
        dims = _fmt_dims((fields.get("dims") or {}).get("value") or product.get("dims_json"))
        if dims:
            attrs["dimension"] = {"key": "dims", "value": dims, "source": "import", "confidence": 0.8}
    return attrs


def get_product(product_id: int, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    row = db.query_one(
        "SELECT * FROM products WHERE id = ? AND workspace_id = ?", (int(product_id), ws)
    )
    if not row:
        raise NotFound(f"商品不存在：{product_id}", "先在商品档案建档，或换一个已在档案里的商品")
    attrs = _product_attrs(ws, row)
    missing = [k for k in ("title", "dimension", "material", "color") if not (attrs.get(k) or {}).get("value")]
    gaps = []
    for key in ("title", "dimension", "material", "capacity", "color", "weight", "load"):
        if not (attrs.get(key) or {}).get("value"):
            gaps.append({
                "field": key, "label": templates.FIELD_LABELS.get(key, key),
                "fix": f"回商品档案补录「{templates.FIELD_LABELS.get(key, key)}」，source=import/manual，不许 AI 补",
            })
    row_out = dict(row)
    row_out["attrs"] = {
        k: {"value": v.get("value"), "source": v.get("source"), "confidence": v.get("confidence")}
        for k, v in attrs.items()
    }
    row_out["missing_fields"] = missing
    row_out["gaps"] = gaps
    row_out["completeness"] = int(row.get("completeness") or round(len([k for k in ("title", "dimension", "material", "capacity", "color") if attrs.get(k)]) / 5 * 100))
    row_out["image_ready"] = bool((attrs.get("title") or {}).get("value") and (attrs.get("dimension") or {}).get("value"))
    return row_out


PRODUCT_STATUS_LABEL = {
    "draft": "草稿", "enriched": "已补全", "ready": "可上架", "locked": "已锁定",
    "listed": "已上架", "archived": "已归档", "rejected": "已驳回",
}
FACT_LABELS = {
    "category_path": "类目路径", "tiktok_category": "TikTok 类目", "category_id": "类目",
    "material": "材质", "finish": "表面工艺", "color": "颜色", "style": "风格", "theme": "主题",
    "dimension": "尺寸", "capacity": "容量", "weight": "重量", "load": "承重",
    "voltage": "电压", "power": "功率", "package_qty": "包装数量", "origin_country": "原产国",
    "brand": "品牌", "feature": "特性标签", "official_sellpoints": "官方卖点",
    "verified_facts": "已核实事实", "rating": "评分", "review_count": "评论数",
    "sold_count": "销量", "shop_name": "店铺", "description": "商品描述",
}
FACT_ORDER = (
    "category_path", "tiktok_category", "category_id", "material", "finish", "color",
    "style", "theme", "dimension", "capacity", "weight", "load", "voltage", "power",
    "package_qty", "origin_country", "brand", "rating", "review_count", "sold_count", "shop_name",
)
BRIEF_IMAGE_MIN = 2
_ITEM_SPLIT = re.compile(r"[,，、;；\n]+")


def _trim(text: Any, limit: int) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _split_items(text: Any, limit: int = 8) -> list[str]:
    items = [item.strip(" -•\t") for item in _ITEM_SPLIT.split(str(text or ""))]
    return [item for item in items if len(item) > 1][:limit]


def _image_rows(ws: str, product_id: int) -> list[dict]:
    return db.query(
        "SELECT * FROM media_assets WHERE workspace_id = ? AND product_id = ? AND kind LIKE 'image%' "
        "ORDER BY sort, id",
        (ws, int(product_id)),
    )


def _product_images(ws: str, product_id: int) -> list[dict]:
    images = []
    for row in _image_rows(ws, product_id):
        base = _base_from_asset(row, ws)
        base["used"] = _base_used(ws, base)
        base["usable"] = bool(base["exists"]) and not base["used"] and not base.get("mock")
        images.append({
            "asset_id": base["asset_id"], "file_url": base["file_url"],
            "width": row.get("width"), "height": row.get("height"),
            "origin": row.get("origin") or "", "status": row.get("status") or "source",
            "rights_status": base["rights_status"], "used": base["used"],
            "usable": base["usable"], "exists": base["exists"], "mock": base.get("mock"),
            "filename": base.get("filename"),
        })
    return images


def list_products(ws: str | None = None, query_args: dict | None = None) -> dict:
    """商品档案目录：真实商品与演示商品都列，按可上架/已补全/草稿排序。

    之前只列 `is_test=1`，导致真实档案（如 #171）在美图工作室里看不到。
    """
    ws = ws or resolve_workspace()
    args = query_args or {}
    q = str(args.get("q") or "").strip().lstrip("#")
    sql = (
        "SELECT id, title, title_en, status, is_test, completeness, category_id, source_type, updated_at "
        "FROM products WHERE workspace_id = ? AND status != 'archived'"
    )
    params: list[Any] = [ws]
    if q:
        sql += " AND (CAST(id AS TEXT) = ? OR title LIKE ? OR title_en LIKE ?)"
        params.extend([q, f"%{q}%", f"%{q}%"])
    sql += (
        " ORDER BY CASE status WHEN 'ready' THEN 0 WHEN 'enriched' THEN 1 WHEN 'draft' THEN 2 ELSE 3 END,"
        " updated_at DESC, id DESC LIMIT 500"
    )
    rows = db.query(sql, tuple(params))
    out = []
    for row in rows:
        attrs = _product_attrs(ws, row)
        images = _image_rows(ws, int(row["id"]))
        cover = None
        for image in images:
            base = _base_from_asset(image, ws)
            if base["file_url"]:
                cover = base["file_url"]
                break
        out.append({
            **row,
            "status_label": PRODUCT_STATUS_LABEL.get(row.get("status"), row.get("status") or "—"),
            "completeness": int(row.get("completeness") or round(
                len([k for k in ("title", "dimension", "material", "capacity", "color") if attrs.get(k)]) / 5 * 100
            )),
            "image_count": len(images),
            "cover_url": cover,
            "image_ready": bool((attrs.get("title") or {}).get("value") and (attrs.get("dimension") or {}).get("value")),
            "missing": [k for k in ("title", "dimension", "material", "color") if not (attrs.get(k) or {}).get("value")],
        })
    return {"products": out, "count": len(out)}


def product_brief(product_id: int, ws: str | None = None) -> dict:
    """商品档案 → 美图工作室 的一键同步包。

    只搬运档案里真实存在的字段，原文照抄并标来源；缺的字段单独列出，不补、不猜。
    """
    ws = ws or resolve_workspace()
    product = get_product(product_id, ws)
    attrs = product.get("attrs") or {}
    facts: list[dict] = []
    for key in FACT_ORDER:
        item = attrs.get(key) or {}
        value = str(item.get("value") or "").strip()
        if value:
            facts.append({
                "key": key, "label": FACT_LABELS.get(key, templates.FIELD_LABELS.get(key, key)),
                "value": _trim(value, 400), "source": item.get("source") or "",
            })
    price_min = str((attrs.get("price_min") or {}).get("value") or "").strip()
    price_max = str((attrs.get("price_max") or {}).get("value") or "").strip()
    currency = str((attrs.get("currency") or {}).get("value") or "").strip()
    if price_min or price_max:
        price = f"{currency} {price_min} – {price_max}" if price_min and price_max and price_min != price_max \
            else f"{currency} {price_min or price_max}"
        facts.append({
            "key": "price", "label": "售价区间", "value": price.strip(),
            "source": (attrs.get("price_min") or {}).get("source") or "",
        })

    selling_points: list[dict] = []
    for key, label in (("official_sellpoints", "官方卖点"), ("verified_facts", "已核实事实"), ("feature", "特性标签")):
        values = _split_items((attrs.get(key) or {}).get("value"))
        if values:
            selling_points = [{"text": _trim(text, 120), "source": key, "source_label": label} for text in values]
            break

    description = _trim((attrs.get("description") or {}).get("value"), 520)
    images = _product_images(ws, int(product_id))
    usable_images = [i for i in images if i["usable"]]
    warnings = []
    if any(i["rights_status"] in ("", "unknown") and i["exists"] for i in images):
        warnings.append("商品图版权状态为 unknown：发布前确认自有/已授权，外部图不能直接当自有实拍")
    if not images:
        warnings.append("档案里没有商品图：先回商品档案上传实拍，再来生成")
    elif len(usable_images) < BRIEF_IMAGE_MIN:
        warnings.append(f"可用底图只有 {len(usable_images)} 张，少于 {BRIEF_IMAGE_MIN} 张，套图批次会拦住")

    missing = product.get("gaps") or []
    prompt_lines = [
        f"商品档案 #{product['id']} · {_trim(product.get('title'), 200)}",
    ]
    category = (attrs.get("category_path") or {}).get("value") or (attrs.get("category_id") or {}).get("value")
    if category and not any(f["key"] == "category_path" for f in facts):
        prompt_lines.append(f"类目：{_trim(category, 120)}")
    prompt_lines.append("档案事实（原文来自商品档案，禁止改写或补编）：")
    for fact in facts:
        prompt_lines.append(f"· {fact['label']}：{fact['value']}")
    if selling_points:
        prompt_lines.append(f"卖点素材（原文：{selling_points[0]['source_label']}）：")
        for point in selling_points:
            prompt_lines.append(f"· {point['text']}")
    if missing:
        prompt_lines.append("缺失项（不得编造；未补就不写进画面/文案）：" + "、".join(m["label"] for m in missing))
    prompt_block = "\n".join(prompt_lines)

    return {
        "product_id": int(product_id),
        "product": {
            "id": product["id"], "title": product.get("title"), "title_en": product.get("title_en"),
            "status": product.get("status"), "status_label": PRODUCT_STATUS_LABEL.get(product.get("status"), product.get("status")),
            "category_id": product.get("category_id"), "source_type": product.get("source_type"),
            "is_test": bool(product.get("is_test")), "completeness": product.get("completeness"),
            "updated_at": product.get("updated_at"), "detail_url": product.get("detail_url"),
            "brand": product.get("brand"),
        },
        "facts": facts,
        "selling_points": selling_points,
        "description_excerpt": description,
        "missing": missing,
        "images": images,
        "counts": {
            "images": len(images), "usable_images": len(usable_images), "facts": len(facts),
            "selling_points": len(selling_points), "missing": len(missing),
        },
        "readiness": {
            "can_generate": len(usable_images) >= BRIEF_IMAGE_MIN,
            "min_images": BRIEF_IMAGE_MIN, "usable_images": len(usable_images),
            "warnings": warnings,
        },
        "prompt_block": prompt_block,
        "synced_at": _now(),
    }


def sync_product(payload: dict, ws: str | None = None, actor: str = "api") -> dict:
    """一键同步：返回同步包并写一条事件留痕（不改商品档案本身）。"""
    ws = ws or resolve_workspace()
    product_id = _int(payload.get("product_id"))
    if not product_id:
        raise BadRequest("缺 product_id", "先用商品档案选一个商品，再点一键同步")
    target = str(payload.get("target") or "").strip()[:40]
    brief = product_brief(product_id, ws)
    brief["target"] = target
    events.emit(
        "studio.product_sync", "product", int(product_id),
        {"target": target, "images": brief["counts"]["images"], "facts": brief["counts"]["facts"],
         "selling_points": brief["counts"]["selling_points"], "missing": [m["field"] for m in brief["missing"]]},
        actor=actor, workspace_id=ws,
    )
    return brief


def list_accounts(ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    rows = db.query(
        "SELECT handle, platform, label, status, id FROM accounts WHERE workspace_id = ? "
        "AND handle IS NOT NULL AND handle != '' GROUP BY handle, platform ORDER BY handle",
        (ws,),
    )
    seen = {}
    for row in rows:
        seen.setdefault(row["handle"], {
            "handle": row["handle"], "platform": row["platform"], "label": row.get("label") or row["handle"],
            "status": row.get("status") or "active",
        })
    return {"accounts": list(seen.values()), "count": len(seen)}


def _style_default(product: dict, account: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    return {
        "product_id": product["id"],
        "account_handle": account,
        "lighting": payload.get("lighting") or "soft diffused studio light, upper left key",
        "background": payload.get("background") or "warm-white seamless studio backdrop",
        "palette": payload.get("palette") or ["#F7F4EE", "#C9B59A", "#4A4238"],
        "lens": payload.get("lens") or "50mm product lens, product occupies 58% of frame",
        "shadow": payload.get("shadow") or "soft contact shadow, no hard edge",
        "post": payload.get("post") or "natural color, no HDR, no glow, no text overlay",
        "negative": payload.get("negative") or "no people, no brand logo, no watermark, no text, no split comparison, no collage",
        "ratio": payload.get("ratio") or "1:1",
    }


def get_thread(product_id: int, account: str, ws: str, create: bool = False,
               payload: dict | None = None) -> dict | None:
    row = db.query_one(
        "SELECT * FROM image_style_threads WHERE workspace_id = ? AND product_id = ? AND account_handle = ? AND backend = 'workbench'",
        (ws, int(product_id), account),
    )
    product = get_product(product_id, ws=ws)
    if row:
        stale = bool(product.get("updated_at") and row.get("product_updated_at") and product["updated_at"] != row["product_updated_at"])
        out = dict(row)
        out["stale"] = stale
        out["stale_reason"] = "商品档案已更新，旧对话/风格线程过期，需要重新 bind" if stale else None
        out["style"] = _loads(row.get("style_json"), {})
        if stale and row.get("status") != "stale":
            db.execute("UPDATE image_style_threads SET status='stale', updated_at=? WHERE id=?", (_now(), row["id"]))
            out["status"] = "stale"
        return out
    if not create:
        return None
    style = _style_default(product, account, payload)
    conv_id = str((payload or {}).get("conversation_id") or f"conv-{product_id}-{re.sub(r'[^a-z0-9]+', '-', account.lower()).strip('-')}-{hashlib.sha1(json.dumps(style, sort_keys=True).encode()).hexdigest()[:10]}")
    conv_url = str((payload or {}).get("conversation_url") or f"mock://chatgpt/conversation/{conv_id}")
    tid = db.execute(
        "INSERT INTO image_style_threads "
        "(workspace_id, product_id, account_handle, backend, conversation_id, conversation_url, "
        " conversation_ref, style_json, style_version, product_updated_at, status, is_test, created_at, updated_at) "
        "VALUES (?, ?, ?, 'workbench', ?, ?, ?, ?, 1, ?, 'active', 1, ?, ?)",
        (ws, int(product_id), account, conv_id, conv_url, conv_id, _json(style),
         product.get("updated_at"), _now(), _now()),
    )
    events.emit("studio.thread_bound", "image_style_thread", tid,
                {"product_id": product_id, "account": account, "conversation_id": conv_id}, actor="api", workspace_id=ws)
    row = db.query_one("SELECT * FROM image_style_threads WHERE id = ?", (tid,))
    out = dict(row)
    out["style"] = style
    out["stale"] = False
    out["stale_reason"] = None
    return out


def bind_conversation(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    product_id = _int(payload.get("product_id"))
    account = str(payload.get("account_handle") or payload.get("account") or "").strip()
    if not product_id or not account:
        raise BadRequest("缺少 product_id / account_handle", "选好商品和账号再绑定对话")
    product = get_product(product_id, ws=ws)
    row = db.query_one(
        "SELECT * FROM image_style_threads WHERE workspace_id=? AND product_id=? AND account_handle=? AND backend='workbench'",
        (ws, product_id, account),
    )
    style = _style_default(product, account, payload)
    conv_id = str(payload.get("conversation_id") or f"conv-{product_id}-{re.sub(r'[^a-z0-9]+', '-', account.lower()).strip('-')}-{hashlib.sha1(json.dumps(style, sort_keys=True).encode()).hexdigest()[:10]}")
    conv_url = str(payload.get("conversation_url") or f"mock://chatgpt/conversation/{conv_id}")
    if row:
        db.execute(
            "UPDATE image_style_threads SET conversation_id=?, conversation_url=?, conversation_ref=?, style_json=?, "
            "product_updated_at=?, status='active', updated_at=? WHERE id=?",
            (conv_id, conv_url, conv_id, _json(style), product.get("updated_at"), _now(), row["id"]),
        )
        tid = row["id"]
    else:
        tid = db.execute(
            "INSERT INTO image_style_threads "
            "(workspace_id, product_id, account_handle, backend, conversation_id, conversation_url, conversation_ref, "
            " style_json, style_version, product_updated_at, status, is_test, created_at, updated_at) "
            "VALUES (?, ?, ?, 'workbench', ?, ?, ?, ?, 1, ?, 'active', 1, ?, ?)",
            (ws, product_id, account, conv_id, conv_url, conv_id, _json(style), product.get("updated_at"), _now(), _now()),
        )
    events.emit("studio.conversation_bound", "image_style_thread", tid,
                {"product_id": product_id, "account": account, "conversation_id": conv_id}, actor="api", workspace_id=ws)
    return get_thread(product_id, account, ws) or {}


def _asset_path_roots() -> tuple[Path, ...]:
    """商品图两条落盘线：m5/m4 生成图在 data/media，档案导入图在 data/uploads/<product_id>/。"""
    return (media.media_root(), settings.DATA_DIR / "uploads")


def _asset_path_ok(path: Path) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    for root in _asset_path_roots():
        try:
            root_resolved = root.resolve()
        except OSError:
            continue
        if resolved == root_resolved or root_resolved in resolved.parents:
            return True
    return False


def _asset_out(row: dict, ws: str) -> dict:
    path = Path(row.get("path") or "")
    mock = str(row.get("path") or "").startswith("mock://")
    exists = (not mock) and path.exists() and path.is_file() and _asset_path_ok(path)
    status = row.get("status") or "source"
    return {
        **row,
        "mock": mock,
        "exists": exists,
        "file_url": None if mock or not exists else f"/api/v1/m5/asset_file?id={row['id']}",
        "filename": "" if mock else path.name,
        "status_label": status,
        "rights_status": row.get("rights_status") or "unknown",
        "qa": _loads(row.get("qa_json"), {}),
    }


def _base_from_asset(row: dict, ws: str) -> dict:
    out = _asset_out(row, ws)
    out["base_key"] = f"asset:{row['id']}"
    out["asset_id"] = int(row["id"])
    out["structure_only"] = False
    out["is_demo_fixture"] = (row.get("origin") == "demo_fixture")
    out["usable"] = bool(out["exists"])
    out["blocked_reason"] = None if out["exists"] else "本地文件缺失"
    if row.get("origin") == "demo_fixture":
        out["warning"] = "演示占位底图：非商品实拍，只允许 mock 联调，真实生成前必须换自有素材"
    return out


def _base_from_reference(row: dict, ws: str) -> dict:
    from modules.m5_studio.reference import _aspect_label
    path = Path(row.get("local_path") or "")
    exists = bool(row.get("local_path")) and path.exists() and path.is_file() and media.path_is_under_media(path)
    rights = row.get("rights_status") or "unknown"
    out = {
        "base_key": f"ref:{row['id']}", "ref_item_id": int(row["id"]),
        "asset_id": row.get("media_asset_id"), "post_id": row.get("post_id"),
        "post_url": row.get("post_url"), "account_handle": row.get("account_handle"),
        "rights_status": rights, "structure_only": rights not in {"licensed", "owned"},
        "exists": exists, "path": row.get("local_path"),
        "file_url": f"/api/v1/m5/reference_file?id={row['id']}" if exists else None,
        "aspect_label": row.get("aspect_label") or "", "warning": "参考原图只拆结构，不复用画面",
        "usable": exists,
        "blocked_reason": None if exists else "参考图未落本地，先采集落图",
    }
    return out


def list_assets(query_args: dict | None = None, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    args = query_args or {}
    sql = "SELECT * FROM media_assets WHERE workspace_id = ? AND kind LIKE 'image%'"
    params: list[Any] = [ws]
    if args.get("product_id"):
        sql += " AND product_id = ?"
        params.append(int(args["product_id"]))
    if args.get("status"):
        sql += " AND status = ?"
        params.append(args["status"])
    if args.get("origin"):
        sql += " AND origin = ?"
        params.append(args["origin"])
    sql += " ORDER BY id DESC LIMIT 200"
    rows = db.query(sql, params)
    return {"assets": [_asset_out(r, ws) for r in rows]}


def context(query_args: dict | None = None, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    args = query_args or {}
    products = list_products(ws=ws)
    product_id = _int(args.get("product_id")) or (products["products"][0]["id"] if products["products"] else None)
    account = str(args.get("account") or args.get("account_handle") or "").strip()
    accounts = list_accounts(ws=ws)["accounts"]
    if not account and accounts:
        account = next((a["handle"] for a in accounts if a.get("platform") == "instagram"), accounts[0]["handle"])
    product = get_product(product_id, ws=ws) if product_id else None
    thread = get_thread(product_id, account, ws, create=False) if product and account else None
    bases: list[dict] = []
    ref_bases: list[dict] = []
    if product:
        asset_rows = db.query(
            "SELECT * FROM media_assets WHERE workspace_id = ? AND product_id = ? AND kind LIKE 'image%' "
            "AND COALESCE(origin,'') NOT IN ('generated','edited','instagram') ORDER BY id DESC",
            (ws, int(product["id"])),
        )
        bases.extend(_base_from_asset(r, ws) for r in asset_rows)
        for b in bases:
            b["used"] = _base_used(ws, b)
            b["selectable"] = bool(b.get("usable")) and not b["used"] and (settings.is_mock or not b.get("is_demo_fixture"))
        ref_rows = db.query(
            "SELECT * FROM reference_items WHERE workspace_id = ? AND local_path IS NOT NULL ORDER BY rank_score DESC NULLS LAST, id DESC LIMIT 30",
            (ws,),
        )
        for r in ref_rows:
            b = _base_from_reference(dict(r), ws)
            b["used"] = _base_used(ws, b)
            b["selectable"] = bool(b.get("usable")) and not b["used"]
            ref_bases.append(b)
    batches = db.query(
        "SELECT * FROM image_batches WHERE workspace_id = ?" + (" AND product_id = ?" if product else "") +
        " ORDER BY id DESC LIMIT 20", (ws, int(product["id"])) if product else (ws,)
    )
    sets = db.query(
        "SELECT * FROM image_sets WHERE workspace_id = ?" + (" AND product_id = ?" if product else "") +
        " ORDER BY id DESC LIMIT 20", (ws, int(product["id"])) if product else (ws,)
    )
    return {
        "products": products["products"], "accounts": accounts,
        "product": product, "account_handle": account,
        "thread": thread, "bases": bases, "reference_bases": ref_bases,
        "batches": [_batch_out(r, ws) for r in batches],
        "sets": [_set_out(r, ws) for r in sets],
        "notes": {
            "base_rule": "每张底图一生只能进入一次生成任务，成功失败都算；参考图只拆结构。",
            "qa_rule": "六项 QA + 复核人全过才是 qa_passed；mock 和参考原图不能进 ready。",
            "style_rule": "商品×账号固定一条风格线程；商品档案更新后旧线程 stale，需重新 bind。",
        },
    }


def seed_demo_bases(payload: dict, ws: str | None = None) -> dict:
    """给演示商品补 3 张“渐变占位底图”。明确标注非商品实拍，只在 mock 联调可用。"""
    ws = ws or resolve_workspace()
    product_id = _int(payload.get("product_id"))
    if not product_id:
        raise BadRequest("缺 product_id", "选一个 is_test=1 的演示商品")
    product = get_product(product_id, ws=ws)
    if not product.get("is_test"):
        raise BadRequest("只允许给 is_test=1 演示商品种演示底图", "真实商品请从商品档案上传自有实拍")
    existing = db.query(
        "SELECT id FROM media_assets WHERE workspace_id=? AND product_id=? AND origin='demo_fixture'",
        (ws, int(product_id)),
    )
    if len(existing) >= 3:
        return {"created": 0, "asset_ids": [r["id"] for r in existing]}
    ids = [r["id"] for r in existing]
    for i in range(len(existing), 3):
        data = phash.demo_png(720, 720, "gradient", shift=80 + i * 120)
        saved = media.save_bytes(
            workspace_id=ws, product_id=int(product_id), kind="image",
            filename=f"demo_base_{product_id}_{i + 1}.png", data=data,
            origin="demo_fixture",
            license_note="演示占位底图：程序生成渐变，不是商品实拍，只允许 mock 联调。",
        )
        db.execute(
            "UPDATE media_assets SET status='source', rights_status='unknown', ai_disclosed=0, updated_at=? WHERE id=?",
            (_now(), saved["asset_id"]),
        )
        ids.append(saved["asset_id"])
    events.emit("studio.demo_bases", "media_asset", None,
                {"product_id": product_id, "count": len(ids)}, actor="api", workspace_id=ws)
    return {"created": max(0, 3 - len(existing)), "asset_ids": ids}


def _resolve_base(raw: Any, ws: str) -> dict:
    if isinstance(raw, str):
        key = raw
    elif isinstance(raw, dict):
        key = str(raw.get("base_key") or raw.get("key") or "")
    else:
        key = ""
    if key.startswith("ref:"):
        item_id = int(key.split(":", 1)[1])
        row = db.query_one("SELECT * FROM reference_items WHERE id=? AND workspace_id=?", (item_id, ws))
        if not row:
            raise BadRequest(f"参考底图不存在：{item_id}", "刷新参考库列表")
        return _base_from_reference(dict(row), ws)
    if key.startswith("asset:"):
        asset_id = int(key.split(":", 1)[1])
        row = media.asset_row(asset_id, ws)
        if not row:
            raise BadRequest(f"底图资产不存在：{asset_id}", "刷新商品素材列表")
        if str(row.get("path") or "").startswith("mock://"):
            raise BadRequest("mock 资产不能当底图", "换真实底图文件；演示占位也不能冒充真实素材")
        return _base_from_asset(row, ws)
    if isinstance(raw, dict):
        if raw.get("ref_item_id"):
            return _resolve_base(f"ref:{raw['ref_item_id']}", ws)
        if raw.get("asset_id"):
            return _resolve_base(f"asset:{raw['asset_id']}", ws)
    raise BadRequest("底图标识不合法", "传 base_key=ref:<id> 或 asset:<id>，或 {ref_item_id}/{asset_id}")


def _base_used(ws: str, base: dict) -> bool:
    if base.get("ref_item_id"):
        row = db.query_one(
            "SELECT id FROM image_generations WHERE workspace_id=? AND base_item_id=? LIMIT 1",
            (ws, int(base["ref_item_id"])),
        )
        if row:
            return True
    if base.get("asset_id"):
        row = db.query_one(
            "SELECT id FROM image_generations WHERE workspace_id=? AND base_asset_id=? LIMIT 1",
            (ws, int(base["asset_id"])),
        )
        if row:
            return True
    return False


def _next_prompt_version(ws: str, product_id: int) -> int:
    row = db.query_one(
        "SELECT MAX(version_no) AS n FROM image_prompt_versions WHERE workspace_id=? AND product_id=?",
        (ws, int(product_id)),
    )
    return int(row["n"] or 0) + 1 if row else 1


def _structure_text(base: dict) -> str:
    if base.get("ref_item_id"):
        row = db.query_one("SELECT * FROM reference_items WHERE id=?", (int(base["ref_item_id"]),))
        if row:
            tags = [row.get("category_tag"), row.get("scene_tags"), row.get("style_tags"), row.get("color_tags")]
            return "参考结构：" + " / ".join(str(t) for t in tags if t) + f"；比例 {base.get('aspect_label') or '未核'}；只取构图/机位/配色。"
    return ""


def _build_prompt(product: dict, attrs: dict, thread: dict, bases: list[dict], user_prompt: str | None) -> tuple[str, str]:
    title = (attrs.get("title") or {}).get("value") or product.get("title")
    dim = (attrs.get("dimension") or {}).get("value") or "尺寸未录入"
    material = (attrs.get("material") or {}).get("value") or "材质未录入"
    color = (attrs.get("color") or {}).get("value") or ""
    style = (thread or {}).get("style") or {}
    structure = " ".join(_structure_text(b) for b in bases if b.get("structure_only"))
    own_base = any(not b.get("structure_only") for b in bases)
    core = (
        f"E-commerce image set for the real product \"{title}\". Product: {dim}; material {material}; color {color}. "
        f"固定风格线程：{style.get('lighting', 'soft diffused studio light')}，{style.get('background', 'warm-white backdrop')}，"
        f"{style.get('lens', '50mm product lens')}；{style.get('negative', 'no people, no logo, no text, no watermark')}. "
        f"{structure} "
        "Generate a new studio photo with our own product as the subject; keep product proportions consistent with the recorded dimensions; "
        "one clean composition, single final image, no fake customer home, no text overlay, no brand logo, no watermark."
        if own_base else
        f"E-commerce image set for the real product \"{title}\". Product: {dim}; material {material}; color {color}. "
        f"固定风格线程：{style.get('lighting')}，{style.get('background')}，{style.get('lens')}；{style.get('negative')}. "
        f"{structure} "
        "参考图只提供结构/机位/光线，不得复用参考画面；商品主体用自有商品重绘，比例与档案一致；单张成品，"
        "single final image, no fake customer home, no text overlay, no brand logo, no watermark."
    )
    if user_prompt:
        core += f" 补充要求：{re.sub(r'\s+', ' ', user_prompt).strip()[:300]}"
    zh = (
        f"商品：{title}；尺寸 {dim}；材质 {material}；颜色 {color}。固定风格线程：{style.get('lighting')} / "
        f"{style.get('background')} / {style.get('lens')}。只生成一张棚拍成品，不复用参考图画面，"
        "无人物、无品牌 logo、无水印、无文字贴片、不做前后对比。"
    )
    return re.sub(r"\s+", " ", core).strip(), zh


def _size_for(ratio: str) -> str:
    w, h = RATIOS.get(ratio, RATIOS["1:1"])
    return f"{w}x{h}"


def create_batch(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    product_id = _int(payload.get("product_id"))
    account = str(payload.get("account_handle") or payload.get("account") or "").strip()
    raw_bases = payload.get("bases") or payload.get("base_keys") or payload.get("base_item_ids") or []
    if not product_id:
        raise BadRequest("缺 product_id", "先选商品")
    if not account:
        raise BadRequest("缺 account_handle", "先选账号；同一商品在不同账号用不同风格线程")
    if not isinstance(raw_bases, list):
        raise BadRequest("bases 必须是数组", "传 2–3 个 base_key，如 ref:12 / asset:41")
    if len(raw_bases) < 2 or len(raw_bases) > 3:
        raise BadRequest("底图必须 2–3 张", "选 2–3 张底图；一张底图一生只能进一次生成任务")
    product = get_product(product_id, ws=ws)
    attrs = _product_attrs(ws, product)
    if not (attrs.get("title") or {}).get("value") or not (attrs.get("dimension") or {}).get("value"):
        raise BadRequest("商品档案缺标题或尺寸，不能出图", "回商品档案补录；不许 AI 补参数")
    thread = get_thread(product_id, account, ws, create=False)
    if not thread:
        raise BadRequest("这个商品×账号还没有风格线程", "先 POST studio/conversation_bind 绑定对话")
    if thread.get("stale"):
        raise ThreadStale("商品档案已更新，旧风格线程 stale，不能继续生成", "重新 bind 对话，再起新批次")
    bases = []
    for raw in raw_bases:
        base = _resolve_base(raw, ws)
        if not base.get("usable"):
            raise BadRequest(f"底图不可用：{base.get('base_key')}", base.get("blocked_reason") or "换一张已落盘的底图")
        if not settings.is_mock and base.get("is_demo_fixture"):
            raise BadRequest("演示占位底图不能用于真实生成", "上传商品实拍或已授权素材；演示环境切回 mock")
        if base.get("is_duplicate"):
            raise BadRequest("重复参考图不能当独立底图", "换一张不同的参考/实拍图")
        bases.append(base)
    keys = [b["base_key"] for b in bases]
    if len(set(keys)) != len(keys):
        raise BadRequest("底图重复", "每张底图只能出现一次")
    used = [b["base_key"] for b in bases if _base_used(ws, b)]
    if used:
        raise BaseUsed(f"底图已用过：{'、'.join(used)}", "同一底图只能进一次生成任务；换新底图或改图走 image_edits")
    ratio = str(payload.get("ratio") or "1:1")
    if ratio not in RATIOS:
        raise BadRequest("比例只支持 1:1 / 4:5 / 9:16", "按平台需要选比例")
    prompt, prompt_zh = _build_prompt(product, attrs, thread, bases, payload.get("prompt"))
    guard_result = guard.check("image_prompt", {"prompt": prompt})
    if not guard_result["pass"]:
        raise BadRequest("提示词没过合规闸门", "；".join(v.get("fix") or v.get("message") for v in guard_result["violations"][:3]),
                         code="E_GUARD_IMAGE_PROMPT", extra={"violations": guard_result["violations"]})
    for base in bases:
        if base.get("ref_item_id"):
            if base.get("structure_only"):
                reuse = guard.check("reference_reuse", {
                    "reference_item_id": base["ref_item_id"], "structure_only": True,
                    "reuse_pixels": False, "operation": "structure_only",
                    "prompt": prompt,
                })
                if not reuse["pass"]:
                    raise BadRequest("参考图复用检查未过", "只拆结构，不复用画面", extra={"violations": reuse["violations"]})
    style = thread.get("style") or {}
    version_no = _next_prompt_version(ws, product_id)
    batch_id = db.execute(
        "INSERT INTO image_batches "
        "(workspace_id, product_id, account_handle, base_item_ids_json, base_asset_ids_json, base_keys_json, "
        " conversation_id, prompt, prompt_zh, model, total, done, failed, status, progress_json, result_json, error, "
        " is_test, created_at, updated_at, thread_id, mock, structure_only, style_json, prompt_version_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'queued', ?, '[]', NULL, 1, ?, ?, ?, ?, ?, ?, ?)",
        (ws, product_id, account,
         _json([b["ref_item_id"] for b in bases if b.get("ref_item_id")]),
         _json([b["asset_id"] for b in bases if b.get("asset_id")]),
         _json(keys), thread.get("conversation_id"), prompt, prompt_zh,
         "mock" if settings.is_mock else "ark-image", len(bases),
         _json({"done": 0, "failed": 0, "total": len(bases)}),
         _now(), _now(), thread["id"], 1 if settings.is_mock else 0,
         1 if all(b.get("structure_only") for b in bases) else 0, _json(style), None),
    )
    prompt_version_id = db.execute(
        "INSERT INTO image_prompt_versions "
        "(workspace_id, product_id, batch_id, version_no, prompt, prompt_zh, guard_json, style_json, is_test, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (ws, product_id, batch_id, version_no, prompt, prompt_zh, _json(guard_result), _json(style), _now()),
    )
    db.execute("UPDATE image_batches SET prompt_version_id=? WHERE id=?", (prompt_version_id, batch_id))
    events.emit("studio.batch_created", "image_batch", batch_id,
                {"product_id": product_id, "account": account, "bases": keys, "ratio": ratio,
                 "prompt_version": version_no, "mock": settings.is_mock}, actor="api", workspace_id=ws)
    done = failed = 0
    results = []
    for base in bases:
        gen_id = _insert_generation(ws, batch_id, product_id, base, prompt, prompt_zh, ratio)
        try:
            asset_id, mock, model, trace = _run_generation(ws, batch_id, gen_id, product_id, base, prompt, ratio)
            done += 1
            results.append({"base_key": base["base_key"], "generation_id": gen_id, "asset_id": asset_id,
                            "status": "done", "mock": mock, "model": model, "trace": trace})
        except Exception as exc:  # noqa: BLE001 - 单张失败不拖垮整批
            failed += 1
            message = str(getattr(exc, "message", exc))[:400]
            db.execute("UPDATE image_generations SET status='failed', error=?, finished_at=?, updated_at=? WHERE id=?",
                       (message, _now(), _now(), gen_id))
            results.append({"base_key": base["base_key"], "generation_id": gen_id, "asset_id": None,
                            "status": "failed", "mock": settings.is_mock, "error": message})
    status = "done" if failed == 0 else ("partial" if done else "failed")
    db.execute(
        "UPDATE image_batches SET done=?, failed=?, status=?, progress_json=?, result_json=?, error=?, updated_at=? WHERE id=?",
        (done, failed, status, _json({"done": done, "failed": failed, "total": len(bases)}),
         _json(results), None if failed == 0 else f"{failed} 张失败", _now(), batch_id),
    )
    events.emit("studio.batch_done", "image_batch", batch_id,
                {"done": done, "failed": failed, "status": status, "mock": settings.is_mock},
                actor="system", workspace_id=ws)
    return get_batch(batch_id, ws=ws)


def _insert_generation(ws: str, batch_id: int, product_id: int, base: dict, prompt: str,
                       prompt_zh: str, ratio: str) -> int:
    try:
        return db.execute(
            "INSERT INTO image_generations "
            "(workspace_id, batch_id, base_asset_id, base_item_id, prompt, prompt_zh, model, status, mock, trace_json, "
            " started_at, is_test, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, 1, ?, ?)",
            (ws, batch_id, base.get("asset_id"), base.get("ref_item_id"), prompt, prompt_zh,
             "mock" if settings.is_mock else "ark-image", 1 if settings.is_mock else 0,
             _json({"base_key": base["base_key"], "structure_only": bool(base.get("structure_only")), "ratio": ratio}),
             _now(), _now(), _now()),
        )
    except Exception as exc:
        if "UNIQUE" in str(exc).upper():
            raise BaseUsed("底图已经被另一个生成任务占用", "每张底图只能进一次生成任务；换新底图") from exc
        raise


def _run_generation(ws: str, batch_id: int, gen_id: int, product_id: int, base: dict,
                    prompt: str, ratio: str) -> tuple[int, bool, str, dict]:
    payload = {"prompt": prompt, "size": _size_for(ratio), "n": 1}
    if not base.get("structure_only") and base.get("path"):
        data_url = media.data_url(base["path"])
        if data_url:
            payload["image"] = data_url
    result = llm.run("image.gen", payload, workspace_id=ws, actor="studio")
    mock = bool(result.get("mock"))
    images = (result.get("data") or {}).get("images") or []
    if not images:
        raise BadRequest("模型没有返回图片", "重试本批；连续失败看 /health 的 llm 状态")
    first = images[0]
    model = str(result.get("model") or ("mock" if mock else "ark-image"))
    if mock or str(first.get("url") or "").startswith("mock://"):
        asset_id = media.record_mock_asset(
            workspace_id=ws, product_id=product_id, kind="image",
            ref=f"studio/batch-{batch_id}/gen-{gen_id}", origin="generated",
            license_note="AI 生成占位（mock）：没有真实图片文件，不能进 ready，也不能发布。",
        )
        db.execute(
            "UPDATE media_assets SET status='draft', batch_id=?, generation_id=?, account_handle=?, "
            "ai_disclosed=1, rights_status='unknown', updated_at=? WHERE id=?",
            (batch_id, gen_id, base.get("account_handle"), _now(), asset_id),
        )
        db.execute(
            "UPDATE image_generations SET output_asset_id=?, status='done', mock=1, model=?, trace_json=?, finished_at=?, updated_at=? WHERE id=?",
            (asset_id, model, _json({"mock": True, "base_key": base["base_key"], "reason": "演示模式未生成真实像素"}),
             _now(), _now(), gen_id),
        )
        return asset_id, True, model, {"mock": True, "base_key": base["base_key"]}
    output_path = first.get("path")
    data = None
    if output_path and Path(str(output_path)).exists():
        data = Path(str(output_path)).read_bytes()
    elif first.get("url"):
        got = media.fetch_bytes(str(first["url"]), timeout=30)
        data = got[0] if got else None
    if not data:
        raise BadRequest("模型返回了图片地址，但下载/落盘失败", "检查外网与模型通道；本次已记为失败，底图仍算已使用")
    ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
    saved = media.save_bytes(
        workspace_id=ws, product_id=product_id, kind="image",
        filename=f"batch_{batch_id}_gen_{gen_id}{ext}", data=data,
        origin="generated", license_note="AI 生成结果；发布前人工确认版权与平台 AI 标注。",
        phash_value=phash.phash_bytes(data),
    )
    asset_id = saved["asset_id"]
    db.execute(
        "UPDATE media_assets SET status='qa_pending', batch_id=?, generation_id=?, account_handle=?, "
        "ai_disclosed=1, rights_status='unknown', width=?, height=?, sha256=?, updated_at=? WHERE id=?",
        (batch_id, gen_id, base.get("account_handle"), None, None, hashlib.sha256(data).hexdigest(), _now(), asset_id),
    )
    db.execute(
        "INSERT INTO asset_lineage (workspace_id, asset_id, parent_asset_id, op, model, prompt, created_at, source_json, is_test) "
        "VALUES (?, ?, ?, 'generate', ?, ?, ?, ?, 1)",
        (ws, asset_id, base.get("asset_id"), model, prompt, _now(),
         _json({"batch_id": batch_id, "generation_id": gen_id, "base_key": base["base_key"]})),
    )
    db.execute(
        "UPDATE image_generations SET output_asset_id=?, status='done', mock=0, model=?, trace_json=?, finished_at=?, updated_at=? WHERE id=?",
        (asset_id, model, _json({"base_key": base["base_key"], "path": str(saved["path"])}), _now(), _now(), gen_id),
    )
    return asset_id, False, model, {"path": str(saved["path"]), "base_key": base["base_key"]}


def _batch_out(row: dict, ws: str) -> dict:
    out = dict(row)
    out["progress"] = _loads(row.get("progress_json"), {"done": row.get("done") or 0, "failed": row.get("failed") or 0, "total": row.get("total") or 0})
    out["results"] = _loads(row.get("result_json"), [])
    out["base_keys"] = _loads(row.get("base_keys_json"), [])
    out["mock"] = bool(row.get("mock"))
    return out


def get_batch(batch_id: int, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    row = db.query_one("SELECT * FROM image_batches WHERE id=? AND workspace_id=?", (int(batch_id), ws))
    if not row:
        raise NotFound(f"图批不存在：{batch_id}", "刷新批次列表")
    out = _batch_out(row, ws)
    gens = db.query(
        "SELECT * FROM image_generations WHERE workspace_id=? AND batch_id=? ORDER BY id",
        (ws, int(batch_id)),
    )
    for gen in gens:
        gen["mock"] = bool(gen.get("mock"))
        asset = media.asset_row(int(gen["output_asset_id"]), ws) if gen.get("output_asset_id") else None
        gen["asset"] = _asset_out(asset, ws) if asset else None
        gen["base_key"] = (_loads(gen.get("trace_json"), {}) or {}).get("base_key")
    out["generations"] = gens
    out["prompt_version"] = db.query_one(
        "SELECT * FROM image_prompt_versions WHERE workspace_id=? AND batch_id=? ORDER BY id DESC LIMIT 1",
        (ws, int(batch_id)),
    )
    return out


def list_batches(query_args: dict | None = None, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    args = query_args or {}
    sql = "SELECT * FROM image_batches WHERE workspace_id=?"
    params: list[Any] = [ws]
    if args.get("product_id"):
        sql += " AND product_id=?"
        params.append(int(args["product_id"]))
    sql += " ORDER BY id DESC LIMIT 50"
    return {"batches": [_batch_out(r, ws) for r in db.query(sql, params)]}


def _load_asset(asset_id: int, ws: str) -> tuple[dict, Path]:
    row = media.asset_row(int(asset_id), ws)
    if not row:
        raise NotFound(f"资产不存在：{asset_id}", "刷新素材列表")
    path_text = str(row.get("path") or "")
    if path_text.startswith("mock://"):
        raise BadRequest("mock 资产没有真实像素，不能 QA/改图", "等真实生成通道或上传实际素材")
    path = Path(path_text)
    if not path.exists() or not path.is_file() or not media.path_is_under_media(path):
        raise BadRequest("资产文件缺失或不在 data/media 下", "重新生成或上传文件")
    return row, path


def submit_qa(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    asset_id = _int(payload.get("asset_id"))
    if not asset_id:
        raise BadRequest("缺 asset_id", "先选一张生成图")
    asset, _path = _load_asset(asset_id, ws)
    if asset.get("status") == "published" or asset.get("status") == "archived":
        raise BadRequest(f"资产状态 {asset['status']} 不能重新 QA", "已发布/归档资产先回滚状态")
    checks = payload.get("checks") or {}
    if not isinstance(checks, dict):
        raise BadRequest("checks 必须是对象", "六项 QA 每项 true/false")
    missing = [k for k in QA_KEYS if checks.get(k) is None]
    if missing:
        raise BadRequest(f"六项 QA 缺项：{'、'.join(QA_LABELS[k] for k in missing)}", "六项逐项勾选 true/false，缺一项都不能过")
    reviewer = str(payload.get("reviewer") or "").strip()
    if not reviewer:
        raise BadRequest("缺复核人", "写清谁复核；AI 不能自己签名")
    for key in QA_KEYS:
        if not isinstance(checks[key], bool):
            raise BadRequest(f"{QA_LABELS[key]} 必须是布尔值", "true 或 false，不允许空")
    passed = all(checks[k] for k in QA_KEYS)
    note = str(payload.get("note") or "").strip()
    db.execute(
        "INSERT INTO image_qa (workspace_id, asset_id, subject_ok, ratio_ok, text_ok, material_ok, compliance_ok, "
        "product_match, passed, reviewer, note, checks_json, is_test, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (ws, asset_id, *[1 if checks[k] else 0 for k in QA_KEYS], 1 if passed else 0,
         reviewer, note, _json(checks), _now()),
    )
    status = "qa_passed" if passed else "qa_failed"
    db.execute(
        "UPDATE media_assets SET status=?, qa_json=?, updated_at=? WHERE id=? AND workspace_id=?",
        (status, _json({"checks": checks, "reviewer": reviewer, "note": note, "passed": passed,
                        "reviewed_at": _now(), "labels": QA_LABELS}), _now(), asset_id, ws),
    )
    events.emit("studio.qa_submitted", "media_asset", asset_id,
                {"passed": passed, "reviewer": reviewer, "checks": checks}, actor="api", workspace_id=ws)
    return {"asset": _asset_out(media.asset_row(asset_id, ws) or {}, ws), "passed": passed, "status": status}


def edit_asset(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    parent_id = _int(payload.get("parent_asset_id") or payload.get("asset_id"))
    if not parent_id:
        raise BadRequest("缺 parent_asset_id", "改图必须指一张真实父图")
    parent, path = _load_asset(parent_id, ws)
    if parent.get("status") not in {"qa_passed", "ready", "published"}:
        raise BadRequest(f"父图状态 {parent.get('status')} 不可改", "先进 QA 通过，再局部改图")
    region = payload.get("region")
    if not region or not isinstance(region, dict):
        raise BadRequest("改图必须给 region", "传局部区域 {x,y,w,h}（0–1 归一化）")
    try:
        x, y, w, h = float(region["x"]), float(region["y"]), float(region["w"]), float(region["h"])
    except (KeyError, TypeError, ValueError):
        raise BadRequest("region 需要 x/y/w/h 数字", "例：{x:0.1,y:0.1,w:0.4,h:0.4}")
    if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1 and x + w <= 1.0001 and y + h <= 1.0001):
        raise BadRequest("region 超出图片范围", "x/y/w/h 用 0–1 归一化，且不越界")
    if w * h > 0.45:
        raise BadRequest("改图区域太大，近似整图重绘", "只改局部，区域面积不超过 45%；换构图请新起批次")
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise BadRequest("缺改图提示词", "写清只改这块区域什么（材质/颜色/细节）")
    if re.search(r"(整图重绘|重新设计|redesign|rebuild the whole|new composition|全图|换背景|replace background)", prompt, re.I):
        raise BadRequest("这属于整图重绘，不是替换式改图", "只描述局部修改；整体方案另起生成批次")
    guard_result = guard.check("image_prompt", {"prompt": prompt})
    if not guard_result["pass"]:
        raise BadRequest("改图提示词没过合规闸门", "；".join(v.get("fix") or v.get("message") for v in guard_result["violations"][:3]),
                         extra={"violations": guard_result["violations"]})
    ratio = "1:1"
    if parent.get("width") and parent.get("height"):
        ratio = f"{parent['width']}:{parent['height']}"
    result = llm.run("image.edit", {
        "prompt": prompt, "image": media.data_url(path), "size": _size_for("1:1"),
        "n": 1, "region": {"x": x, "y": y, "w": w, "h": h},
    }, workspace_id=ws, actor="studio")
    images = (result.get("data") or {}).get("images") or []
    if not images:
        raise BadRequest("模型没有返回改图结果", "重试；连续失败看 /health")
    first = images[0]
    mock = bool(result.get("mock")) or str(first.get("url") or "").startswith("mock://")
    if mock:
        asset_id = media.record_mock_asset(
            workspace_id=ws, product_id=parent.get("product_id"), kind="image",
            ref=f"studio/edit-{parent_id}-{int(datetime.now().timestamp())}", origin="edited",
            license_note="AI 改图占位（mock）：没有真实文件，不能 QA/进图组/发布。",
        )
        status = "draft"
        mock_value = 1
    else:
        data = None
        if first.get("path") and Path(str(first["path"])).exists():
            data = Path(str(first["path"])).read_bytes()
        elif first.get("url"):
            got = media.fetch_bytes(str(first["url"]), timeout=30)
            data = got[0] if got else None
        if not data:
            raise BadRequest("改图返回地址下载失败", "检查外网；本次未产出资产")
        ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
        saved = media.save_bytes(
            workspace_id=ws, product_id=parent.get("product_id"), kind="image",
            filename=f"edit_{parent_id}_{int(datetime.now().timestamp())}{ext}", data=data,
            origin="edited", license_note="AI 局部改图结果；发布前人工确认版权与 AI 标注。",
            phash_value=phash.phash_bytes(data),
        )
        asset_id = saved["asset_id"]
        status = "qa_pending"
        mock_value = 0
    edit_id = db.execute(
        "INSERT INTO image_edits "
        "(workspace_id, parent_asset_id, region_json, prompt, output_asset_id, status, is_test, created_at, "
        " model, prompt_zh, trace_json, error, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'done', 1, ?, ?, ?, ?, NULL, ?)",
        (ws, parent_id, _json({"x": x, "y": y, "w": w, "h": h}), prompt, asset_id, _now(),
         str(result.get("model") or ("mock" if mock else "ark-image")), None,
         _json({"parent_path": str(path), "region": region, "mock": mock}), _now()),
    )
    db.execute(
        "UPDATE media_assets SET status=?, batch_id=?, generation_id=NULL, edit_id=?, account_handle=?, "
        "ai_disclosed=1, rights_status='unknown', updated_at=? WHERE id=?",
        (status, parent.get("batch_id"), edit_id, parent.get("account_handle"), _now(), asset_id),
    )
    db.execute(
        "INSERT INTO asset_lineage (workspace_id, asset_id, parent_asset_id, op, model, prompt, created_at, source_json, is_test) "
        "VALUES (?, ?, ?, 'replace', ?, ?, ?, ?, 1)",
        (ws, asset_id, parent_id, str(result.get("model") or "mock"), prompt, _now(),
         _json({"edit_id": edit_id, "region": region, "mock": mock})),
    )
    if mock_value:
        db.execute("UPDATE media_assets SET status='draft' WHERE id=?", (asset_id,))
    events.emit("studio.asset_edited", "media_asset", asset_id,
                {"parent_asset_id": parent_id, "edit_id": edit_id, "mock": mock}, actor="api", workspace_id=ws)
    return {"asset": _asset_out(media.asset_row(asset_id, ws) or {}, ws), "edit_id": edit_id,
            "lineage": {"asset_id": asset_id, "parent_asset_id": parent_id, "op": "replace"}}


def _set_out(row: dict, ws: str) -> dict:
    out = dict(row)
    out["ai_disclosure"] = _loads(row.get("ai_disclosure_json"), {})
    assets = db.query(
        "SELECT sa.ordinal, sa.role, a.* FROM image_set_assets sa JOIN media_assets a ON a.id = sa.asset_id "
        "WHERE sa.workspace_id=? AND sa.set_id=? ORDER BY sa.ordinal",
        (ws, int(row["id"])),
    )
    for asset in assets:
        asset["asset_id"] = asset["id"]
    out["assets"] = assets
    return out


def create_set(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    product_id = _int(payload.get("product_id"))
    asset_ids = payload.get("asset_ids") or payload.get("assets") or []
    if not product_id:
        raise BadRequest("缺 product_id", "图组要绑定商品")
    if not isinstance(asset_ids, list) or len(asset_ids) < 2:
        raise BadRequest("图组至少 2 张", "选 2 张以上 qa_passed 的成品；参考原图 / mock 不能进组")
    if len(set(str(a) for a in asset_ids)) != len(asset_ids):
        raise BadRequest("图组资产重复", "每张图只出现一次")
    confirmed = str(payload.get("rights_status") or "").strip().lower()
    if confirmed in {"", "unknown", "reference_only"}:
        raise BadRequest("进组前必须确认成品版权", "每张成品确认 owned / licensed；AI 生成结果默认 unknown，不能直接发布")
    if confirmed not in {"owned", "licensed"}:
        raise BadRequest("版权确认只支持 owned / licensed", "自有素材选 owned；有授权选 licensed 并留备注")
    items = []
    for raw in asset_ids:
        asset_id = _int(raw)
        row = media.asset_row(asset_id, ws)
        if not row:
            raise BadRequest(f"资产不存在：{asset_id}", "刷新素材列表")
        if str(row.get("path") or "").startswith("mock://"):
            raise BadRequest(f"资产 #{asset_id} 是 mock 占位，不能进图组", "真实生成并过六项 QA 后再进组")
        if row.get("origin") in {"instagram", "reference"} or row.get("source_item_id"):
            raise BadRequest(f"资产 #{asset_id} 是参考原图，不能进图组", "参考原图只拆结构；先重新生成/改图")
        if row.get("status") not in {"qa_passed", "ready"}:
            raise BadRequest(f"资产 #{asset_id} 状态 {row.get('status')} 不是 qa_passed", "六项 QA + 复核人全过再进组")
        if not row.get("ai_disclosed"):
            raise BadRequest(f"资产 #{asset_id} 缺 AI 披露标记", "所有生成图 ai_disclosed=1；补标记后再进组")
        if int(row.get("product_id") or 0) != product_id:
            raise BadRequest(f"资产 #{asset_id} 不属于这个商品", "图组内所有成品必须同一商品")
        qa = _loads(row.get("qa_json"), {})
        if not qa.get("passed"):
            raise BadRequest(f"资产 #{asset_id} 的 QA 记录不完整", "重新提交六项 QA")
        db.execute(
            "UPDATE media_assets SET rights_status=?, status='ready', updated_at=? WHERE id=? AND workspace_id=?",
            (confirmed, _now(), asset_id, ws),
        )
        items.append({**row, "rights_status": confirmed, "status": "ready"})
    title = str(payload.get("title") or f"商品图组 · p{product_id}")
    disclosure = {"required": True, "mode": "label", "text": "AI 生成", "disclosed": True,
                  "note": "发布时保留平台 AI 标注；不得删除。"}
    set_id = db.execute(
        "INSERT INTO image_sets (workspace_id, product_id, hero_asset_id, status, source_item_ids_json, title, version, "
        " is_test, created_at, updated_at, ai_disclosure_json, name) "
        "VALUES (?, ?, ?, 'ready', ?, ?, 1, 1, ?, ?, ?, ?)",
        (ws, product_id, int(asset_ids[0]), _json(payload.get("source_item_ids") or []), title, _now(), _now(),
         _json(disclosure), title),
    )
    for ordinal, asset_id in enumerate(asset_ids):
        role = "main" if ordinal == 0 else ("detail" if ordinal < 3 else "scene")
        db.execute(
            "INSERT INTO image_set_assets (workspace_id, set_id, asset_id, ordinal, role, is_test, created_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)",
            (ws, set_id, int(asset_id), ordinal, role, _now()),
        )
    events.emit("studio.set_created", "image_set", set_id,
                {"product_id": product_id, "asset_ids": asset_ids, "rights_status": confirmed}, actor="api", workspace_id=ws)
    return get_set(set_id, ws=ws)


def get_set(set_id: int, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    row = db.query_one("SELECT * FROM image_sets WHERE id=? AND workspace_id=?", (int(set_id), ws))
    if not row:
        raise NotFound(f"图组不存在：{set_id}", "刷新图组列表")
    return _set_out(row, ws)


def list_sets(query_args: dict | None = None, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    args = query_args or {}
    sql = "SELECT * FROM image_sets WHERE workspace_id=?"
    params: list[Any] = [ws]
    if args.get("product_id"):
        sql += " AND product_id=?"
        params.append(int(args["product_id"]))
    sql += " ORDER BY id DESC LIMIT 50"
    return {"sets": [_set_out(r, ws) for r in db.query(sql, params)]}


def reorder_set(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    set_id = _int(payload.get("set_id"))
    asset_ids = payload.get("asset_ids") or payload.get("order")
    if not set_id or not isinstance(asset_ids, list) or not asset_ids:
        raise BadRequest("缺 set_id / asset_ids", "按新顺序传完整 asset_ids")
    row = db.query_one("SELECT * FROM image_sets WHERE id=? AND workspace_id=?", (set_id, ws))
    if not row:
        raise NotFound(f"图组不存在：{set_id}", "刷新图组")
    existing = [int(r["asset_id"]) for r in db.query(
        "SELECT asset_id FROM image_set_assets WHERE workspace_id=? AND set_id=? ORDER BY ordinal", (ws, set_id)
    )]
    if sorted(existing) != sorted(int(a) for a in asset_ids):
        raise BadRequest("新顺序必须覆盖图组全部资产，不能增删", "传完整 asset_ids")
    # 唯一约束 (set_id, ordinal)：先挪到负数临时位，再落最终顺序
    for i, asset_id in enumerate(asset_ids):
        db.execute("UPDATE image_set_assets SET ordinal=? WHERE workspace_id=? AND set_id=? AND asset_id=?",
                   (-(i + 1), ws, set_id, int(asset_id)))
    for i, asset_id in enumerate(asset_ids):
        db.execute("UPDATE image_set_assets SET ordinal=?, role=? WHERE workspace_id=? AND set_id=? AND asset_id=?",
                   (i, "main" if i == 0 else ("detail" if i < 3 else "scene"), ws, set_id, int(asset_id)))
    db.execute("UPDATE image_sets SET hero_asset_id=?, updated_at=? WHERE id=? AND workspace_id=?",
               (int(asset_ids[0]), _now(), set_id, ws))
    events.emit("studio.set_reordered", "image_set", set_id,
                {"asset_ids": [int(a) for a in asset_ids]}, actor="api", workspace_id=ws)
    return get_set(set_id, ws=ws)


def _asset_local_name(row: dict) -> str:
    path = Path(row.get("path") or "")
    if str(row.get("path") or "").startswith("mock://"):
        return "数据缺失（mock 无文件）"
    return path.name if path.exists() else "数据缺失"


def export_group(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    set_id = _int(payload.get("set_id"))
    product_id = _int(payload.get("product_id"))
    if set_id:
        data = get_set(set_id, ws=ws)
    else:
        sets = list_sets({"product_id": product_id} if product_id else {}, ws=ws)["sets"]
        if not sets:
            raise NotFound("没有图组可导出", "先建图组")
        data = sets[0]
    if not data.get("assets"):
        raise BadRequest("图组没有资产", "先建图组")
    product = get_product(data["product_id"], ws=ws)
    rows = []
    for asset in data["assets"]:
        rows.append({
            "ordinal": asset["ordinal"] + 1, "role": asset["role"], "asset_id": asset["id"],
            "filename": _asset_local_name(asset), "status": asset.get("status"),
            "rights_status": asset.get("rights_status"), "ai_disclosed": asset.get("ai_disclosed"),
            "qa_passed": (_loads(asset.get("qa_json"), {}) or {}).get("passed"),
            "reviewer": (_loads(asset.get("qa_json"), {}) or {}).get("reviewer"),
            "path": asset.get("path"), "file_url": None if str(asset.get("path") or "").startswith("mock://") else f"/api/v1/m5/asset_file?id={asset['id']}",
        })
    group_csv = write_csv(f"图组清单_p{data['product_id']}", columns=[
        ("顺序", "ordinal"), ("角色", "role"), ("资产ID", "asset_id"), ("文件名", "filename"),
        ("状态", "status"), ("版权", "rights_status"), ("AI披露", "ai_disclosed"),
        ("QA通过", "qa_passed"), ("复核人", "reviewer"), ("本地路径", "path"),
    ], rows=rows)
    gens = db.query(
        "SELECT g.*, p.version_no FROM image_generations g "
        "LEFT JOIN image_prompt_versions p ON p.batch_id = g.batch_id AND p.workspace_id = g.workspace_id "
        "WHERE g.workspace_id=? AND g.output_asset_id IN (" + ",".join("?" * len(data["assets"])) + ") ORDER BY g.id",
        (ws, *[a["id"] for a in data["assets"]]),
    )
    prompt_rows = [{
        "batch_id": g["batch_id"], "generation_id": g["id"], "version_no": g.get("version_no"),
        "model": g.get("model"), "prompt": g.get("prompt"), "status": g.get("status"),
    } for g in gens]
    prompt_csv = write_csv(f"提示词书_p{data['product_id']}", columns=[
        ("批次", "batch_id"), ("生成ID", "generation_id"), ("版本", "version_no"),
        ("模型", "model"), ("提示词", "prompt"), ("状态", "status"),
    ], rows=prompt_rows)
    return {
        "product": product["title"], "set_id": data["id"], "set_status": data["status"],
        "cover_asset_id": data["hero_asset_id"], "assets": rows,
        "ai_disclosure": data.get("ai_disclosure"),
        "files": [group_csv, prompt_csv],
        "notes": ["参考原图不在图组内；所有成品为重新生成/改图。",
                  "mock 资产文件名写“数据缺失”，不冒充真实文件。",
                  "发布前仍需人工确认版权与平台 AI 标注。"],
    }


def asset_file(asset_id: int, ws: str | None = None) -> tuple[Path, str]:
    ws = ws or resolve_workspace()
    row = media.asset_row(int(asset_id), ws)
    if not row:
        raise NotFound(f"资产不存在：{asset_id}", "刷新素材列表")
    path_text = str(row.get("path") or "")
    if path_text.startswith("mock://"):
        raise NotFound("mock 资产没有真实文件", "演示模式只登记占位，不提供假图下载")
    path = Path(path_text)
    if not path.exists() or not path.is_file() or not _asset_path_ok(path):
        raise NotFound("资产文件缺失", "重新生成或上传")
    return path, media.media_mime(path)


__all__ = [
    "QA_KEYS", "QA_LABELS", "ASSET_STATUSES", "RATIOS", "get_product", "list_products",
    "product_brief", "sync_product",
    "list_accounts", "get_thread", "bind_conversation", "list_assets", "context",
    "seed_demo_bases", "create_batch", "get_batch", "list_batches", "submit_qa",
    "edit_asset", "create_set", "get_set", "list_sets", "reorder_set", "export_group",
    "asset_file",
]
