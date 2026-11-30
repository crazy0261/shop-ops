"""W6 v2 本地预检：22 项基础检查 + 文案/属性双闸门 + 平台 listing_check 预留。

输出 readiness：
- ready=true 才能进 ready / submitted；
- missing 是 hard 不过的字段清单（code/field/label/fix），页面必须逐条展示；
- warning 不阻断，但会显示原因与修法。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from core import db, guard, workspace as core_workspace
from core.errors import AppError
from modules.m3_listing import categories, platform_client, store

TITLE_MIN = 25
TITLE_MAX = 255
DESC_MIN = 200
BULLET_MIN = 3
BULLET_MAX = 5
BULLET_CHARS = 220
IMAGE_MIN = 1
IMAGE_RECOMMENDED = 3
IMAGE_MAX = 9
PRICE_MIN = 0.01
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _check(code: str, label: str, level: str, ok: bool, message: str = "",
           fix: str = "", field: str = "") -> dict:
    return {"code": code, "label": label, "level": level, "ok": bool(ok),
            "message": message, "fix": fix, "field": field}


def _asset_info(asset_id: int, ws: str) -> dict | None:
    row = db.query_one(
        "SELECT id, path, kind, is_test FROM media_assets WHERE id = ? AND workspace_id = ?", (asset_id, ws)
    )
    if not row:
        return None
    info = platform_client.media_info(row["path"])
    return {"asset_id": asset_id, "path": row["path"], "kind": row["kind"], "is_test": bool(row["is_test"]), "media": info}


def _images(listing: dict, ws: str) -> tuple[list[dict], list[int]]:
    payload = listing.get("payload") or {}
    asset_ids = payload.get("asset_ids") or []
    if not asset_ids:
        asset_ids = [img.get("asset_id") for img in listing.get("images") or [] if img.get("asset_id")]
    assets = []
    missing = []
    for asset_id in asset_ids:
        info = _asset_info(int(asset_id), ws)
        if info:
            assets.append(info)
        else:
            missing.append(int(asset_id))
    return assets, missing


def _category(listing: dict, ws: str) -> dict | None:
    payload = listing.get("payload") or {}
    key = listing.get("category_key") or (payload.get("category") or {}).get("key")
    if not key:
        return None
    try:
        return categories.validate_leaf(key, ws)
    except ValueError:
        return None


def _required_attrs(listing: dict) -> list[str]:
    payload = listing.get("payload") or {}
    key = listing.get("category_key") or (payload.get("category") or {}).get("key")
    cat = categories.category_for(key)
    return list((cat or {}).get("required_attrs") or [])


def check(listing: dict, workspace_id: str | None = None) -> dict:
    ws = workspace_id or core_workspace.current_workspace()
    payload = listing.get("payload") or {}
    title = str(listing.get("title") or payload.get("title") or "")
    bullets = listing.get("bullets") or payload.get("bullets") or []
    desc = str(listing.get("description") or payload.get("description") or "")
    images, missing_assets = _images(listing, ws)
    category_node = _category(listing, ws)
    price = payload.get("price") or {}
    stock = payload.get("stock")
    variants = payload.get("variants") or []
    logistics = payload.get("logistics") or {}
    compliance = payload.get("compliance") or {}
    attrs = payload.get("attributes") or {}
    attr_sources = payload.get("attribute_sources") or {}

    checks: list[dict] = []
    add = checks.append

    # 1 标题非空 + 长度
    title_ok = bool(title.strip()) and TITLE_MIN <= len(title) <= TITLE_MAX
    add(_check("PRE_TITLE_REQUIRED", "标题非空且 25–255", "hard", title_ok,
               f"标题 {len(title)} 字符" if title else "标题为空",
               f"写 25–255 字符的英文标题（当前 {len(title)}）", "title"))

    # 2 标题/正文不能有中文
    no_cjk = bool(title) and not CJK_RE.search(title) and not CJK_RE.search(desc)
    add(_check("PRE_TITLE_SCRIPT", "英文 Listing 无中文字符", "hard", no_cjk,
               "标题/描述出现中文" if not no_cjk else "未发现中文字符",
               "把中文标题与描述改成英文；中文备注留在内部档案", "title/description"))

    # 3 类目必须是树里的叶子
    add(_check("PRE_CATEGORY_LEAF", "类目为 tiktok_categories 叶子", "hard", bool(category_node),
               (category_node or {}).get("path") or "未选择/不是叶子",
               "打开类目树选择叶子；不许手填类目文本", "category_key"))

    # 4 类目 ID 是否已核对（仅提醒，沙箱可用）
    cat_id = (category_node or {}).get("tiktok_category_id")
    add(_check("PRE_CATEGORY_ID", "平台类目 ID 已核对", "warn", bool(cat_id),
               f"category_id={cat_id}" if cat_id else "类目 ID 未核对（演示树）",
               "到 TikTok 测试店后台确认真实 category_id 后回填；核对前只走沙箱", "category.tiktok_category_id"))

    # 5 品牌
    brand = str(payload.get("brand") or "").strip()
    add(_check("PRE_BRAND", "品牌必填", "hard", bool(brand), brand or "品牌为空",
               "没有品牌就填 No Brand；有授权品牌再填真实品牌", "brand"))

    # 6 关键词长度
    keywords = payload.get("keywords") or []
    keyword_text = ", ".join(str(x) for x in keywords) if isinstance(keywords, list) else str(keywords)
    add(_check("PRE_KEYWORDS_LEN", "关键词 ≤250 字符", "hard", len(keyword_text) <= 250,
               f"{len(keyword_text)} 字符", "删到 250 字符以内，不要把整段描述塞进关键词", "keywords"))

    # 7 图片数量
    count = len(images)
    add(_check("PRE_IMAGE_COUNT", "图片 ≥1 张", "hard", count >= IMAGE_MIN and not missing_assets,
               f"{count} 张" + (f"；缺素材 {missing_assets}" if missing_assets else ""),
               "先上传至少 1 张主图；建议 3–9 张", "images.asset_ids"))

    # 8 图片规格
    bad_sizes = []
    non_square = []
    for item in images:
        media = item.get("media") or {}
        if not media.get("ok"):
            bad_sizes.append(f"#{item['asset_id']} 读不出尺寸")
        elif media.get("width", 0) < 600 or media.get("height", 0) < 600:
            bad_sizes.append(f"#{item['asset_id']} {media.get('width')}×{media.get('height')}")
        elif media.get("width") != media.get("height"):
            non_square.append(f"#{item['asset_id']} {media.get('width')}×{media.get('height')}")
    spec_ok = not bad_sizes and bool(images)
    add(_check("PRE_IMAGE_SPEC", "主图 ≥600×600 且 1:1", "hard", spec_ok,
               "；".join(bad_sizes) if bad_sizes else ("建议补正方形主图" if non_square else "尺寸合格"),
               "主图裁成 1:1、至少 600×600；不要拉伸变形", "images"))

    # 9 图片数量上限
    add(_check("PRE_IMAGE_MAX", "图片 ≤9 张", "hard", count <= IMAGE_MAX,
               f"{count} 张", "删到 9 张以内", "images"))

    # 10 描述非空
    add(_check("PRE_DESC_REQUIRED", "描述非空", "hard", bool(desc.strip()),
               f"{len(desc)} 字符" if desc else "描述为空", "补商品描述，不能只写一句", "description"))

    # 11 描述长度
    add(_check("PRE_DESC_LEN", "描述 200–4000 字符", "hard", DESC_MIN <= len(desc) <= 4000,
               f"{len(desc)} 字符", f"补到至少 {DESC_MIN} 字符，讲清规格/场景/包装", "description"))

    # 12 五点数量
    add(_check("PRE_BULLETS_COUNT", "五点 3–5 条", "hard", BULLET_MIN <= len(bullets) <= BULLET_MAX,
               f"{len(bullets)} 条", "保留 3–5 条，别把一段话拆成十几条", "bullets"))

    # 13 五点长度
    long_bullets = [i + 1 for i, text in enumerate(bullets) if len(str(text)) > BULLET_CHARS]
    add(_check("PRE_BULLETS_LEN", f"每条卖点 ≤{BULLET_CHARS} 字符", "hard", not long_bullets,
               f"第 {long_bullets} 条超长" if long_bullets else "长度合格",
               "每条只讲一个卖点，删形容词", "bullets"))

    # 14 必填属性
    required = _required_attrs(listing)
    missing_attrs = [key for key in required if not str(attrs.get(key) or "").strip()]
    add(_check("PRE_ATTR_REQUIRED", "类目必填属性齐全", "hard", not missing_attrs,
               "缺：" + "、".join(missing_attrs) if missing_attrs else "必填属性齐全",
               f"补 {'、'.join(required) or '类目必填属性'}；值必须来自商品档案", "attributes"))

    # 15 属性来源（guard product_attrs 双闸门）
    guard_attr = guard.check("product_attrs", {
        "product_id": listing.get("product_id"), "attrs": attrs, "sources": attr_sources,
    })
    add(_check("PRE_ATTR_SOURCE", "属性值有来源且非 AI 编造", "hard", guard_attr.get("pass"),
               "；".join(v.get("message", "") for v in guard_attr.get("violations") or []) or "来源合格",
               "；".join(v.get("fix", "") for v in guard_attr.get("violations") or []) or "保持 source=import/manual/demo",
               "attribute_sources"))
    for idx, violation in enumerate(guard_attr.get("violations") or [], start=1):
        add(_check(f"PRE_ATTR_SOURCE_{idx}", f"属性闸门 {idx}", "hard", False,
                   violation.get("message", ""), violation.get("fix", ""), "attribute_sources"))

    # 16 价格
    try:
        amount = float(price.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    currency = str(price.get("currency") or "USD").upper()
    add(_check("PRE_PRICE", "价格 >0 USD", "hard", amount >= PRICE_MIN and currency == "USD",
               f"{amount:.2f} {currency}", "填有效价格；当前市场只支持 USD", "price.amount"))

    # 17 库存
    try:
        stock_num = int(stock)
    except (TypeError, ValueError):
        stock_num = 0
    add(_check("PRE_STOCK", "库存 >0", "hard", stock_num > 0,
               f"{stock_num}", "补真实可售库存，不要把 0 提交上去", "stock"))

    # 18 SKU / 变体价格库存
    sku = str(listing.get("sku") or payload.get("sku") or "").strip()
    duplicate = db.query_one(
        "SELECT id FROM listings WHERE workspace_id = ? AND sku = ? AND id != ?",
        (ws, sku, listing.get("id")),
    ) if sku else None
    variant_bad = []
    for i, variant in enumerate(variants, start=1):
        try:
            vp = float((variant.get("price") or {}).get("amount") or variant.get("price") or 0)
        except (TypeError, ValueError):
            vp = 0
        try:
            vs = int(variant.get("stock") or 0)
        except (TypeError, ValueError):
            vs = 0
        if vp <= 0 or vs <= 0:
            variant_bad.append(f"第{i}个变体")
    add(_check("PRE_SKU_CHECK", "SKU 非空且唯一；变体价格/库存有效", "hard",
               bool(sku) and not duplicate and not variant_bad,
               (f"SKU={sku}" if sku else "SKU 为空") + ("；已重复" if duplicate else "") +
               ("；" + "、".join(variant_bad) if variant_bad else ""),
               "SKU 用店铺唯一编码；每个变体都要价格>0、库存>0", "sku"))

    # 19 包装重量/尺寸
    try:
        weight = float(logistics.get("package_weight_g") or 0)
    except (TypeError, ValueError):
        weight = 0
    dims = logistics.get("package_dims_cm") or {}
    dims_ok = all(str(dims.get(k) or "").strip() not in {"", "0"} for k in ("length", "width", "height")) if isinstance(dims, dict) else False
    add(_check("PRE_PACKAGE", "包装重量>0，三边尺寸齐全", "hard", weight > 0 and dims_ok,
               f"{weight:g}g / {dims if isinstance(dims, dict) else dims}",
               "补包装后重量和三边尺寸；不要用单品裸重替代", "logistics"))

    # 20 合规勾选
    compliance_keys = ("chemical_free", "no_battery", "no_carcinogen", "not_dangerous")
    missing_compliance = [k for k in compliance_keys if k not in compliance or compliance.get(k) is None]
    add(_check("PRE_COMPLIANCE", "合规四项均已勾选", "hard", not missing_compliance,
               "缺/未选：" + "、".join(missing_compliance) if missing_compliance else "四项已勾选",
               "逐项确认真实情况后再勾；不确定就停下问供应商", "compliance"))

    # 21 平台 listing_check（预留真实接口）
    platform_payload = {
        "title": title, "description": desc,
        "images": [img.get("platform_uri") for img in listing.get("images") or [] if img.get("platform_uri")],
        "category_path": (category_node or {}).get("path") or listing.get("category_path"),
        "price": price,
    }
    platform_result = platform_client.listing_check(platform_payload)
    issues = platform_result.get("codes") or []
    hard_issues = [x for x in issues if x.get("code") != "E_PLATFORM_IMAGE"]
    add(_check("PRE_PLATFORM_CHECK", "平台侧 listing_check", "hard", not hard_issues,
               "；".join(x.get("message", "") for x in hard_issues) or "本地沙箱检查通过",
               "；".join(x.get("fix", "") for x in hard_issues) or "提交前仍会再跑一次", "platform"))

    # 22 定时（未设置=立即上架，不阻断）
    schedule = payload.get("schedule_at") or listing.get("schedule_at")
    schedule_ok = True
    message = "未设定时，提交后立即上架"
    if schedule:
        try:
            when = datetime.fromisoformat(str(schedule).replace("Z", "+00:00"))
            schedule_ok = when.tzinfo is not None and when > datetime.now(timezone.utc)
            message = f"定时 {schedule}"
        except ValueError:
            schedule_ok = False
            message = f"定时格式不合法：{schedule}"
    add(_check("PRE_SCHEDULE", "定时时间合法", "hard", schedule_ok, message,
               "定时必须晚于当前时间且带时区；不确定就清空走立即上架", "schedule_at"))

    # 文案闸门：作为额外阻断项，不混进 22 项基础检查计数
    guard_text = guard.check("listing_text", {
        "title": title, "bullets": bullets, "desc": desc, "keywords": payload.get("keywords") or [],
        "lang": listing.get("lang") or "en", "market": payload.get("market") or "US",
    })
    guard_checks = []
    if guard_text.get("pass"):
        guard_checks.append(_check("GUARD_TEXT", "文案合规闸门", "hard", True, "通过", "", "listing_text"))
    else:
        for idx, violation in enumerate(guard_text.get("violations") or [], start=1):
            guard_checks.append(_check(f"GUARD_TEXT_{idx}", f"文案闸门 {idx}", "hard", False,
                                       violation.get("message", ""), violation.get("fix", ""), "listing_text"))

    all_checks = checks + guard_checks
    missing = [
        {"code": c["code"], "field": c["field"], "label": c["label"], "message": c["message"], "fix": c["fix"]}
        for c in all_checks if c["level"] == "hard" and not c["ok"]
    ]
    warnings = [
        {"code": c["code"], "field": c["field"], "label": c["label"], "message": c["message"], "fix": c["fix"]}
        for c in all_checks if c["level"] == "warn"
    ]
    ready = not missing
    return {
        "ok": ready, "pass": ready, "ready": ready,
        "missing": missing, "warnings": warnings,
        "checks": all_checks,
        "base_checks": checks,
        "guard_checks": guard_checks,
        "counts": {"hard": len([c for c in all_checks if c["level"] == "hard"]),
                   "warn": len(warnings), "passed": len([c for c in all_checks if c["ok"]]),
                   "total": len(all_checks), "missing": len(missing)},
        "category": category_node,
        "images": images,
        "platform": platform_result,
        "ws": ws,
    }


def require_ready(workspace_id: str | None = None) -> dict:
    """给 API 复用的异常包装：调用方自己拿结果，这里只提供文案。"""
    return {"message": "预检未通过，不能提交", "hint": "逐条修 missing 清单后重跑预检；不许绕过"}


precheck = check
