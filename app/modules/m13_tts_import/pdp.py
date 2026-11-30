"""TikTok 商城商品页（PDP）解析：把公开页面里的 `__MODERN_ROUTER_DATA__` 抽成商品档案草稿。

只读公开 HTML，不登录、不调私有接口；页面里没有的东西一律留空进 missing，
不估算成本、不补行业均值（数据红线第八条）。
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

import requests

from core import db
from core.errors import BadRequest
from modules.m1_sourcing.adapters.base import decimal_str
from modules.m2_product import templates

# https://shop.tiktok.com/us/pdp/<标题 slug>-<商品ID>?...
URL_RE = re.compile(
    r"^https://(?:www\.)?shop\.tiktok\.com/(?P<region>[a-z]{2})/pdp/(?P<slug>[^/?#]+)/(?P<pid>\d{15,25})",
    re.I,
)
ROUTER_RE = re.compile(r'<script[^>]*id="__MODERN_ROUTER_DATA__"[^>]*>(.*?)</script>', re.S)
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36"
)
FIELD_SOURCE = "tiktok_pdp"

_WEIGHT_SPEC_RE = re.compile(r"(item|product|package|net)\s*weight|^weight$", re.I)
_DIMS_SPEC_RE = re.compile(r"(product|package|item)?\s*(dimension|size)s?$", re.I)
_NUM_UNIT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(kg|g|oz|lb|lbs|pound|mm|cm|in|inch|inches|毫米|厘米|英寸)?", re.I)
_WEIGHT_FACTORS = {"g": 1.0, "kg": 1000.0, "oz": 28.3495, "lb": 453.592, "lbs": 453.592, "pound": 453.592}
_LEN_FACTORS = {"mm": 1.0, "毫米": 1.0, "cm": 10.0, "厘米": 10.0, "in": 25.4, "inch": 25.4, "inches": 25.4, "英寸": 25.4}


def parse_url(url: str) -> dict:
    """从商品链接里取地区与商品 ID；不是 PDP 链接就直接拒绝。"""
    text = (url or "").strip()
    if not text:
        raise BadRequest("请填 TikTok 商城商品链接", "形如 https://shop.tiktok.com/us/pdp/xxx-1234567890123456789", code="E_TTS_URL")
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"}:
        raise BadRequest(f"链接不是 http(s)：{text[:80]}", "从浏览器地址栏整条复制", code="E_TTS_URL")
    match = URL_RE.match(text)
    if not match:
        raise BadRequest(
            "这不是 TikTok 商城商品详情链接",
            "只认 https://shop.tiktok.com/<地区>/pdp/<标题>-<商品ID>；店铺首页、搜索结果页导不进来",
            code="E_TTS_URL",
        )
    return {
        "region": match.group("region").lower(),
        "product_id": match.group("pid"),
        "slug": match.group("slug"),
        "url": text.split("?")[0],
    }


def fetch_html(url: str, *, timeout: int = 25, retries: int = 1) -> tuple[str, str]:
    """抓 PDP HTML。失败重试一次；被风控拦下时报清楚原因，不返回半成品。"""
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    reason = ""
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        except requests.RequestException as exc:
            reason = f"{type(exc).__name__}（本机网络/代理）"
            continue
        if resp.status_code >= 400:
            reason = f"HTTP {resp.status_code}"
            continue
        html = resp.text or ""
        if "__MODERN_ROUTER_DATA__" not in html:
            reason = "页面里没有商品数据（可能被风控、地区限制或商品已下架）"
            continue
        return html, resp.url
    raise BadRequest(
        f"抓不到这个商品页：{reason or '未知原因'}",
        "确认链接能在浏览器直接打开；换网络/稍后重试；仍失败就先手动归档",
        code="E_TTS_FETCH",
    )


def extract_router_data(html: str) -> dict:
    match = ROUTER_RE.search(html)
    if not match:
        raise BadRequest(
            "页面结构变了：找不到 __MODERN_ROUTER_DATA__",
            "TikTok 改版时会出现；把链接和截图发回，我按新结构补解析",
            code="E_TTS_PARSE",
        )
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise BadRequest("商品数据不是合法 JSON", "页面可能被截断；重试一次", code="E_TTS_PARSE") from exc


def _page_node(router: dict) -> dict:
    loader = (router.get("loaderData") or {}) if isinstance(router, dict) else {}
    for key, value in loader.items():
        if isinstance(value, dict) and "/pdp/" in str(key):
            return value
    raise BadRequest("商品数据块缺失", "这个链接可能不是商品详情页", code="E_TTS_PARSE")


def _locate_product(page_node: dict) -> tuple[dict, dict, int]:
    """返回 (product_info, 组件 data, 组件下标)。商品块位置随页面配置变，按内容找。"""
    for index, comp in enumerate(page_node.get("page_config", {}).get("components_map") or []):
        data = (comp or {}).get("component_data") or {}
        info = data.get("product_info")
        if isinstance(info, dict) and info.get("title") and isinstance(info.get("skus"), list):
            return info, data, index
    raise BadRequest(
        "页面里没有商品详情块",
        "可能是广告位页面或商品已下架；换成正常商品链接再试",
        code="E_TTS_PARSE",
    )


def _breadcrumbs(page_node: dict) -> list[dict]:
    """面包屑在单独组件里，位置不固定；按内容找，找不到就空着（不猜类目）。"""
    for comp in page_node.get("page_config", {}).get("components_map") or []:
        crumbs = (comp or {}).get("component_data", {}).get("bread_crumbs")
        if isinstance(crumbs, list) and crumbs:
            return [c for c in crumbs if isinstance(c, dict) and c.get("name")]
    return []


def _leaf_category(data: dict) -> tuple[str | None, str | None]:
    cats = data.get("categories") or []
    leaf = next((c for c in cats if isinstance(c, dict) and c.get("is_leaf")), None)
    if leaf is None and cats:
        leaf = max((c for c in cats if isinstance(c, dict)), key=lambda c: int(c.get("level") or 0), default=None)
    if leaf is None:
        return None, None
    return (str(leaf.get("category_id") or "") or None, str(leaf.get("category_name") or "") or None)


def _image_url(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    urls = item.get("url_list") or []
    if not urls:
        return None
    return {
        "url": str(urls[0]),
        "width": item.get("width"),
        "height": item.get("height"),
        "uri": item.get("uri"),
    }


def _join_text(values: list[str]) -> str:
    return "\n".join(v.strip() for v in values if v and v.strip())


def _parse_imperial_weight(text: str) -> int | None:
    match = _NUM_UNIT_RE.search(text or "")
    if not match:
        return None
    value = float(match.group(1))
    unit = (match.group(2) or "g").lower()
    factor = _WEIGHT_FACTORS.get(unit)
    if factor is None:
        return None
    grams = int(round(value * factor))
    return grams if grams > 0 else None


def _parse_imperial_dims(text: str) -> dict | None:
    numbers = _NUM_UNIT_RE.findall(text or "")
    if len(numbers) < 3:
        return None
    unit = next((n[1] for n in numbers if n[1]), None) or "cm"
    factor = _LEN_FACTORS.get(unit.lower())
    if factor is None:
        return None
    parts = [float(n[0]) * factor for n in numbers[:3]]
    if any(p <= 0 for p in parts):
        return None
    return {
        "length_mm": round(parts[0], 1),
        "width_mm": round(parts[1], 1),
        "height_mm": round(parts[2], 1),
    }


def _specs_weight_dims(specs: list[dict]) -> tuple[int | None, dict | None]:
    weight = None
    dims = None
    for spec in specs:
        name = str(spec.get("name") or "")
        value = str(spec.get("value") or "")
        if weight is None and _WEIGHT_SPEC_RE.search(name) and value:
            weight = _parse_imperial_weight(value)
        if dims is None and _DIMS_SPEC_RE.search(name) and value:
            dims = _parse_imperial_dims(value)
    return weight, dims


def _field(key: str, value: Any, evidence: dict, unit: str | None = None, confidence: float = 1.0) -> dict | None:
    if value in (None, "", [], {}):
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return {
        "key": key,
        "value": text,
        "unit": unit,
        "source": FIELD_SOURCE,
        "confidence": confidence,
        "evidence": json.dumps(evidence, ensure_ascii=False),
    }


SPEC_FIELD_MAP = {
    "material": "material",
    "color": "color",
    "style": "style",
    "feature": "feature",
    "brand": "brand",
    "finish": "finish",
    "theme": "theme",
    "voltage": "voltage",
    "power": "power",
    "capacity": "capacity",
}


def _sku_props(sku: dict) -> tuple[str, str]:
    props = sku.get("sku_sale_props") or []
    values = [str(p.get("prop_value") or "").strip() for p in props if isinstance(p, dict)]
    labels = [
        f"{p.get('prop_name')}: {p.get('prop_value')}"
        for p in props
        if isinstance(p, dict) and p.get("prop_name") and p.get("prop_value")
    ]
    return " / ".join(v for v in values if v) or "", " / ".join(labels)


def build_draft(router: dict, source: dict) -> dict:
    """把路由数据归一成档案草稿：字段带来源与 JSON 路径证据，缺项列进 missing。"""
    page_node = _page_node(router)
    info, comp_data, comp_index = _locate_product(page_node)
    path_prefix = f"components_map[{comp_index}].component_data.product_info"

    crumbs = _breadcrumbs(page_node)
    title_text = str(info.get("title") or "").strip()
    crumb_names = [
        str(c.get("name")).strip()
        for c in crumbs
        if str(c.get("name") or "").strip() not in {"TikTok Shop"} and str(c.get("name") or "").strip() != title_text
    ]
    category_path = " > ".join(crumb_names) or None
    leaf_id, leaf_name = _leaf_category(comp_data)

    images = [img for img in (_image_url(i) for i in (info.get("images") or [])) if img]
    detail_images = []
    for block in info.get("desc_blocks") or []:
        if isinstance(block, dict) and block.get("type") == "image":
            img = _image_url(block.get("image") or {})
            if img:
                detail_images.append(img)

    text_blocks = [
        str(b.get("text") or "").strip()
        for b in (info.get("desc_blocks") or [])
        if isinstance(b, dict) and b.get("type") == "text"
    ]
    description = _join_text(text_blocks) or None

    specs = [s for s in (info.get("specifications") or []) if isinstance(s, dict) and s.get("name")]
    weight, dims = _specs_weight_dims(specs)

    price = info.get("price") or {}
    price_min = decimal_str(price.get("min_sku_price"))
    price_max = decimal_str(price.get("max_sku_price"))
    origin_min = decimal_str(price.get("min_sku_original_price"))
    currency = str(price.get("currency") or "") or None

    skus: list[dict] = []
    for raw in info.get("skus") or []:
        if not isinstance(raw, dict):
            continue
        name, label = _sku_props(raw)
        sku_price = raw.get("price") or {}
        skus.append({
            "sku_id": str(raw.get("sku_id") or "") or None,
            "variant_name": label or name or None,
            "prop_values": name or None,
            "stock": raw.get("stock") if isinstance(raw.get("stock"), int) else None,
            "status": raw.get("status"),
            "price": decimal_str(sku_price.get("sale_price_format")),
            "origin_price": decimal_str(sku_price.get("origin_price_format")),
            "currency": str(sku_price.get("currency_name") or currency or "") or None,
        })

    seller = info.get("seller") or {}
    review = info.get("review") or {}
    logistic = info.get("logistic") or {}
    compliance = info.get("compliance") or {}
    video = info.get("header_video") or {}

    evidence = {"page_url": source["url"], "json_path": path_prefix, "fetched_at": db.now_iso()}
    fields: list[dict] = []

    def add(key: str, value: Any, sub_path: str, unit: str | None = None) -> None:
        row = _field(key, value, {**evidence, "json_path": f"{path_prefix}{sub_path}"}, unit=unit)
        if row:
            fields.append(row)

    add("title", info.get("title"), ".title")
    add("title_en", info.get("title"), ".title")
    add("description", description, ".desc_blocks")
    add("category_path", category_path, ".bread_crumbs")
    add("tiktok_category", leaf_name, ".categories")
    add("detail_url", source["url"], "")
    add("price_min", price_min, ".price.min_sku_price", unit=currency)
    add("price_max", price_max, ".price.max_sku_price", unit=currency)
    add("price_origin_min", origin_min, ".price.min_sku_original_price", unit=currency)
    add("currency", currency, ".price.currency")
    add("sold_count", info.get("sold_count"), ".sold_count")
    add("rating", review.get("product_rating"), ".review.product_rating")
    add("review_count", review.get("review_count"), ".review.review_count")
    add("shop_name", seller.get("name"), ".seller.name")
    add("shop_id", seller.get("seller_id"), ".seller.seller_id")
    add("shop_rating", seller.get("rating_value"), ".seller.rating_value")
    add("shop_followers", seller.get("follower_count"), ".seller.follower_count")
    add("shipping_name", logistic.get("delivery_name"), ".logistic.delivery_name")
    add("shipping_lead_time", logistic.get("lead_time"), ".logistic.lead_time")
    add("shipping_free", "是" if logistic.get("free_shipping") else "否", ".logistic.free_shipping")
    add("shipping_fee", (logistic.get("shipping_fee") or {}).get("price_str"), ".logistic.shipping_fee")
    add("weight_g", weight, ".specifications", unit="g")
    add("dims", dims, ".specifications")
    for spec in specs:
        key = SPEC_FIELD_MAP.get(str(spec.get("name") or "").strip().lower())
        if key:
            add(key, spec.get("value"), ".specifications")

    attributes = {
        "region": source["region"],
        "product_id": source["product_id"],
        "specifications": specs,
        "skus": [
            {"sku_id": s["sku_id"], "props": s["variant_name"], "price": s["price"], "origin_price": s["origin_price"]}
            for s in skus
        ],
        "compliance": compliance.get("contents") or [],
        "video_url": (video.get("post_url") if video.get("media_type") == "video" else None),
        "parse_source": "tiktok_shop_pdp_html",
    }

    template = templates.pick_template(category_path)
    label_map = templates.labels()
    known_keys = {row["key"] for row in fields}
    covered = {
        "title": bool(info.get("title")),
        # TikTok 叶子类目进 tiktok_category_id；内部类目要人工映射，不擅自替换
        "category_id": False,
        "cost_cny": False,
        "weight_g": bool(weight),
        "dims": bool(dims),
        "main_image": bool(images),
        "package_weight_g": False,
        "brand": "brand" in known_keys,
        "description": bool(description),
    }
    missing = [
        k for k in template["required"]
        if not covered.get(k, k in known_keys)
    ]

    return {
        **source,
        "fetched_at": evidence["fetched_at"],
        "title": info.get("title"),
        "title_en": info.get("title"),
        "description": description,
        "category_path": category_path,
        "category_leaf_id": leaf_id,
        "category_leaf_name": leaf_name,
        "breadcrumbs": crumb_names,
        "price": {
            "min": price_min,
            "max": price_max,
            "origin_min": origin_min,
            "currency": currency,
            "text": price.get("real_price"),
        },
        "sold_count": info.get("sold_count"),
        "rating": review.get("product_rating"),
        "review_count": review.get("review_count"),
        "shop": {
            "id": str(seller.get("seller_id") or "") or None,
            "name": seller.get("name"),
            "rating": seller.get("rating_value"),
            "followers": seller.get("follower_count"),
            "product_count": seller.get("product_count"),
        },
        "images": images,
        "detail_images": detail_images,
        "video_url": attributes["video_url"],
        "skus": skus,
        "specifications": specs,
        "weight_g": weight,
        "dims": dims,
        "shipping": {
            "name": logistic.get("delivery_name"),
            "lead_time": logistic.get("lead_time"),
            "min_days": logistic.get("delivery_min_days"),
            "max_days": logistic.get("delivery_max_days"),
            "free": bool(logistic.get("free_shipping")),
            "fee": (logistic.get("shipping_fee") or {}).get("price_str"),
        },
        "compliance": compliance.get("contents") or [],
        "attributes": attributes,
        "fields": fields,
        "missing": missing,
        "missing_labels": [label_map.get(k, k) for k in missing],
        "template": {"id": template["id"], "label": template["label"]},
        "counts": {
            "images": len(images) + len(detail_images),
            "skus": len(skus),
            "specs": len(specs),
            "fields": len(fields),
        },
    }


def fetch_draft(url: str) -> dict:
    """链接 → 草稿。整个过程只读公开页面。"""
    source = parse_url(url)
    html, final_url = fetch_html(source["url"])
    router = extract_router_data(html)
    draft = build_draft(router, {**source, "url": final_url})
    draft["html_bytes"] = len(html)
    return draft
