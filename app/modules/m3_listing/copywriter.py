"""W6 文案生成：标题 / 五点卖点 / 描述 / 属性表 / 多语言。

铁律：
- 只用 product_fields 里的事实，**不新增参数**（重量/尺寸/材质只能来自档案）；
- 真实模式走 core/llm.py（text.copy / text.translate）；
- mock 模式不假装"模型生成"：用规则拼装并标 draft_source=rule_mock，结构一致可联调；
- 草稿仍必须过 guard，没过不许进下一步。
"""

from __future__ import annotations

import json
import re
from decimal import Decimal

from config import settings
from core import llm
from core.errors import AppError
from modules.m2_product.selection import inputs as sel_inputs
from modules.m3_listing import categories

ATTR_KEYS = ("material", "color", "dimensions", "weight", "capacity", "package_includes")


def _dims_text(product: dict) -> str:
    """从 products.dims_json 生成可核对的尺寸文本，兼容 mm 与 cm 两种口径。"""
    raw = product.get("dims_json")
    if not raw:
        return ""
    try:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        return ""
    if all(k in data for k in ("length_mm", "width_mm", "height_mm")):
        return f"{data['length_mm']} x {data['width_mm']} x {data['height_mm']} mm"
    if all(k in data for k in ("l", "w", "h")):
        return f"{data['l']} x {data['w']} x {data['h']} cm"
    return ""


def build_attrs(product: dict, fields: dict, facts: dict) -> tuple[dict, dict]:
    """属性表只来自档案：material/color 用 product_fields；dimensions/weight 可回落到 products 行。"""
    attrs: dict[str, str] = {}
    sources: dict[str, dict] = {}
    for key in ATTR_KEYS:
        if facts.get(key):
            attrs[key] = facts[key]
            src = fields.get(key) or {}
            sources[key] = {"source": src.get("source") or "manual", "confidence": src.get("confidence")}
    if "dimensions" not in attrs:
        text = _dims_text(product)
        if text:
            attrs["dimensions"] = text
            sources["dimensions"] = {"source": "product", "confidence": 1.0}
    if "weight" not in attrs and product.get("weight_g"):
        attrs["weight"] = f"{str(product['weight_g']).strip()} g"
        sources["weight"] = {"source": "product", "confidence": 1.0}
    if "package_includes" not in attrs and facts.get("package_qty"):
        try:
            qty = int(float(facts["package_qty"]))
            attrs["package_includes"] = f"{qty} pc"
        except (TypeError, ValueError):
            attrs["package_includes"] = facts["package_qty"]
        src = fields.get("package_qty") or {}
        sources["package_includes"] = {"source": src.get("source") or "manual", "confidence": src.get("confidence")}
    return attrs, sources
MAX_TITLE = 255
MAX_BULLET_CHARS = 220
TITLE_TARGET = 180


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", str(text or "")))


def facts_from(fields: dict) -> dict[str, str]:
    facts = {}
    for key, item in fields.items():
        value = _clean(item.get("value"))
        if value:
            facts[key] = value
    return facts


def _feature_lines(facts: dict) -> list[str]:
    lines = []
    for index in range(1, 6):
        value = facts.get(f"feature_{index}")
        if value:
            lines.append(value)
    return lines


def _scenario_lines(facts: dict) -> list[str]:
    lines = []
    for index in range(1, 4):
        value = facts.get(f"scenario_{index}")
        if value:
            lines.append(value)
    return lines


def rule_draft(product: dict, facts: dict, market_cfg: dict, lang: str = "en") -> dict:
    """不依赖模型的可复算草稿：只拼档案事实，缺什么就不写什么。"""
    title_core = facts.get("title_en") or product.get("title") or ""
    color = facts.get("color")
    material = facts.get("material")
    suffix = " ".join(part for part in (color, material) if part)
    title = title_core if not suffix else f"{title_core} - {suffix}"
    if len(title) > MAX_TITLE:
        title = title[:MAX_TITLE].rsplit(" ", 1)[0]
    if len(title) > TITLE_TARGET:
        candidate = title_core
        if len(candidate) >= int(market_cfg.get("title_min") or 25):
            title = candidate[:MAX_TITLE]

    bullets: list[str] = []
    for line in _feature_lines(facts)[:3]:
        bullets.append(line[:MAX_BULLET_CHARS])
    specs = []
    if material:
        specs.append(f"Material: {material}.")
    if facts.get("dimensions"):
        specs.append(f"Dimensions: {facts['dimensions']}.")
    if facts.get("weight"):
        specs.append(f"Weight: {facts['weight']}.")
    if specs:
        bullets.append(" ".join(specs)[:MAX_BULLET_CHARS])
    if facts.get("package_includes"):
        bullets.append(f"Package includes: {facts['package_includes']}."[:MAX_BULLET_CHARS])
    if len(bullets) < 3:
        scenarios = _scenario_lines(facts)
        for scenario in scenarios:
            if len(bullets) >= 3:
                break
            bullets.append(f"Made for {scenario}."[:MAX_BULLET_CHARS])
    if len(bullets) < 3:
        bullets.append("See the product images for the full layout and scale."[:MAX_BULLET_CHARS])

    spec_lines = []
    for key, label in (("material", "Material"), ("color", "Color"), ("dimensions", "Dimensions"),
                       ("weight", "Weight"), ("package_includes", "Package")):
        if facts.get(key):
            spec_lines.append(f"- {label}: {facts[key]}")
    bullets_text = "".join(f"\n- {line}" for line in bullets)

    scenarios = _scenario_lines(facts)
    desc_parts = [
        title,
        "",
        "About this item",
        bullets_text.strip(),
    ]
    if scenarios:
        desc_parts += ["", "Where it fits", "".join(f"\n- {s}" for s in scenarios)]
    if spec_lines:
        desc_parts += ["", "Specifications", "\n".join(spec_lines)]
    desc_parts += ["", "Please review the specifications and package contents above before ordering."]
    desc = "\n".join(desc_parts).strip()

    attrs = {}
    for key in ATTR_KEYS:
        if facts.get(key):
            attrs[key] = facts[key]

    return {
        "title": title.strip(),
        "bullets": bullets,
        "desc": desc,
        "attrs": attrs,
        "draft_source": "rule",
        "notes": {
            "fact_keys": sorted(facts.keys()),
            "scenarios": scenarios,
            "rule_note": "规则拼装：只使用 product_fields 事实；没有参数的字段一律留空",
        },
    }


def _prompt(product: dict, facts: dict, market_cfg: dict, lang: str) -> str:
    return (
        "Write a TikTok Shop product listing in JSON only.\n"
        'Schema: {"title": str, "bullets": [str], "description": str}\n'
        f"Market: {market_cfg.get('market', 'US')}. Language: {lang}.\n"
        f"Title: {market_cfg.get('title_min', 25)}-{market_cfg.get('title_max', 255)} characters. "
        f"Bullets: {market_cfg.get('bullet_min', 3)}-{market_cfg.get('bullet_max', 5)} items, each <= {MAX_BULLET_CHARS} chars. "
        f"Description: at least {market_cfg.get('desc_min', 200)} characters.\n"
        "Rules: use ONLY the facts below. Do not invent weight, dimensions, material, certification, sales or reviews. "
        "No absolute claims (best/No.1/100%), no medical claims, no brand names. Plain, specific, shopper-friendly English.\n"
        f"Product: {json.dumps(product.get('title'), ensure_ascii=False)}\n"
        f"Facts: {json.dumps(facts, ensure_ascii=False)}"
    )


def _parse_model_output(text: str) -> dict | None:
    text = (text or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n", "", text)
        text = re.sub(r"\n```$", "", text).strip()
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    title = _clean(data.get("title"))
    bullets = data.get("bullets")
    desc = _clean(data.get("description") or data.get("desc"))
    if not title or not isinstance(bullets, list) or not desc:
        return None
    return {"title": title, "bullets": [_clean(b) for b in bullets if _clean(b)], "desc": desc}


def generate(product: dict, fields: dict, market_inputs: dict, market: str = "US", lang: str = "en") -> dict:
    market_cfg = categories.market_config(market)
    market_cfg = dict(market_cfg, market=market)
    facts = facts_from(fields)
    attrs, attr_sources = build_attrs(product, fields, facts)
    facts_view = dict(facts)
    for key, value in attrs.items():
        if not facts_view.get(key):
            facts_view[key] = value
    draft = rule_draft(product, facts_view, market_cfg, lang)
    draft["attrs"] = attrs
    draft["attr_sources"] = attr_sources
    meta = {"mock": settings.is_mock, "model": None, "fallback": False, "notes": []}

    if settings.is_mock:
        draft["draft_source"] = "rule_mock"
        meta["notes"].append("演示模式：未调用真实模型，当前草稿由规则拼装（draft_source=rule_mock）")
        if _has_cjk(draft["title"]) or _has_cjk(draft["desc"]):
            meta["notes"].append("标题/描述含中文：演示模式不做翻译，语言闸门会拦住；给商品档案补 title_en 或配置真实模型通道")
        return {**draft, "meta": meta, "market": market, "lang": lang, "market_cfg": market_cfg}

    try:
        result = llm.run("text.copy", {"prompt": _prompt(product, facts, market_cfg, lang),
                                      "target_lang": lang, "market": market,
                                      "temperature": 0.4, "max_tokens": 1200}, actor="m3")
        parsed = _parse_model_output((result.get("data") or {}).get("text", ""))
        meta["model"] = result.get("model")
        if parsed:
            draft.update({
                "title": parsed["title"],
                "bullets": parsed["bullets"],
                "desc": parsed["desc"],
                "draft_source": "llm",
            })
        else:
            draft["draft_source"] = "rule_fallback"
            meta["fallback"] = True
            meta["notes"].append("模型返回不是约定 JSON，已落回规则拼装并标记 rule_fallback")
    except AppError as exc:
        draft["draft_source"] = "rule_fallback"
        meta["fallback"] = True
        meta["notes"].append(f"模型调用失败（{exc.code}）：{exc.message}；已落回规则拼装，额度/限流请重试")
        meta["error"] = {"code": exc.code, "message": exc.message, "hint": exc.hint}

    if lang and lang != "en":
        try:
            result = llm.run("text.translate", {"text": json.dumps({"title": draft["title"], "bullets": draft["bullets"],
                                                                    "description": draft["desc"]}, ensure_ascii=False),
                                                "source_lang": "en", "target_lang": lang}, actor="m3")
            translated = _parse_model_output((result.get("data") or {}).get("text", ""))
            if translated:
                draft.update({"title": translated["title"], "bullets": translated["bullets"], "desc": translated["desc"]})
                draft["draft_source"] = draft["draft_source"].replace("rule", "rule+translate")
        except AppError as exc:
            meta["notes"].append(f"翻译失败（{exc.code}）：{exc.message}；英文草稿保留，语言闸门会拦")
    return {**draft, "meta": meta, "market": market, "lang": lang, "market_cfg": market_cfg}


def build_price(product: dict, market_inputs: dict) -> dict:
    item = market_inputs.get("market_price") or {}
    price = sel_inputs.dec(item.get("value"))
    return {
        "amount": None if price is None else str(price.quantize(Decimal("0.01"))),
        "currency": "USD",
        "source": item.get("source") or "missing",
        "note": "" if price is not None else "市场价待补：先在上游选品台补齐，否则不许提交",
    }
