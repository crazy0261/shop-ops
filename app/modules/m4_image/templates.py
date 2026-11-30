"""W7 图组模板：主图 / 场景图 / 细节图 / 尺寸图 / 对比图（只做规格对比）。

原则：
- 提示词只填 products / product_fields 里真实存在的值，缺哪个就报缺，不许 AI 补参数；
- 每条提示词出厂前过 core.guard.check("image_prompt")；这里再做一道“品牌词”本地扫描；
- 对比图只允许规格并列，提示词里不出现 before/after 与前后效果。
"""

from __future__ import annotations

import json
import re
from typing import Any

from core import guard

FIELD_LABELS = {
    "dimension": "尺寸",
    "material": "材质",
    "weight": "重量",
    "capacity": "容量",
    "color": "颜色",
    "load": "承重",
    "voltage": "电压",
    "power": "功率",
    "title": "标题",
}

ALIASES = {
    "尺寸": "dimension", "长宽高": "dimension", "dimensions": "dimension", "size": "dimension",
    "材质": "material", "面料": "material", "fabric": "material",
    "颜色": "color", "colour": "color",
    "重量": "weight", "weight_g": "weight", "weight": "weight",
    "容量": "capacity", "volume": "capacity",
    "承重": "load", "load": "load", "bearing": "load",
    "电压": "voltage", "功率": "power", "watt": "power",
}

RATIO_SIZES = {"1:1": (1080, 1080), "9:16": (1080, 1920)}

TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "key": "main", "seq": 1, "label": "主图", "ratios": ("1:1", "9:16"),
        "required": (), "spec": "白/暖白底、主体居中、无文字贴片、无水印、无人物",
        "purpose": "平台首图：一眼看清是什么、什么质感",
    },
    {
        "key": "scene", "seq": 2, "label": "场景图", "ratios": ("1:1", "9:16"),
        "required": ("dimension",), "spec": "棚拍布景（合成场景），非买家实拍；比例与真实尺寸一致",
        "purpose": "让买家判断放进家里占多大地方",
    },
    {
        "key": "detail", "seq": 3, "label": "细节图", "ratios": ("1:1",),
        "required": ("material",), "spec": "微距；纹理/走线/厚度可辨；不夸大材质",
        "purpose": "用材质细节建立信任，替代空口承诺",
    },
    {
        "key": "size", "seq": 4, "label": "尺寸图", "ratios": ("1:1", "9:16"),
        "required": ("dimension",), "spec": "线稿 + 尺寸标注；标注文字必须与 product_fields 完全一致",
        "purpose": "降低因尺寸误解导致的退货",
    },
    {
        "key": "compare", "seq": 5, "label": "对比图（仅规格）", "ratios": ("1:1",),
        "required": ("dimension", "capacity"), "spec": "两个规格并排，只用真实参数；禁止前后效果/使用前后",
        "purpose": "帮买家选规格，不做效果承诺",
    },
)

TEMPLATE_BY_KEY = {t["key"]: t for t in TEMPLATES}


def canonical_attrs(fields: dict[str, dict], product: dict) -> dict[str, dict]:
    """把 product_fields 归一成 canonical key；dims_json 作为 products 表里的真实字段兜底。"""
    attrs: dict[str, dict] = {}
    for key, item in fields.items():
        canon = ALIASES.get(str(key).strip().lower(), ALIASES.get(str(key).strip(), str(key).strip().lower()))
        value = (item.get("value") or "").strip()
        if not value:
            continue
        attrs[canon] = {
            "key": key, "value": value,
            "source": item.get("source") or "manual",
            "confidence": item.get("confidence"),
        }
    if "title" not in attrs:
        title = (product.get("title") or "").strip()
        if title:
            attrs["title"] = {"key": "title", "value": title, "source": "import", "confidence": 1.0}
    if "dimension" not in attrs:
        raw = (product.get("dims_json") or "").strip()
        if raw:
            text = _format_dims(raw)
            if text:
                attrs["dimension"] = {"key": "dims_json", "value": text, "source": "import", "confidence": 0.75}
    return attrs


def _format_dims(raw: str) -> str:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    if isinstance(value, dict):
        parts = [str(value[k]) for k in ("length", "width", "height", "长", "宽", "高") if value.get(k)]
        unit = str(value.get("unit") or "")
        if parts:
            return " × ".join(parts) + (f" {unit}" if unit else "")
    if isinstance(value, list):
        return " × ".join(str(v) for v in value)
    if isinstance(value, (int, float, str)):
        return str(value)
    return ""


def gaps_for(template_key: str, attrs: dict[str, dict]) -> list[dict]:
    template = TEMPLATE_BY_KEY[template_key]
    gaps = []
    for key in template["required"]:
        if key not in attrs:
            gaps.append({"field": key, "label": FIELD_LABELS.get(key, key),
                         "fix": f"回商品档案补录「{FIELD_LABELS.get(key, key)}」，source=import/manual，不许 AI 补"})
    if not (attrs.get("title") or {}).get("value") and not template["required"]:
        # 标题为空：主图也做不了，交给上层报缺
        gaps.append({"field": "title", "label": "标题", "fix": "商品标题为空，先补标题"})
    return gaps


def brand_hits(text: str) -> list[str]:
    hits = sorted({m.group(0).strip() for _, pattern in guard.BRAND_PATTERNS for m in pattern.finditer(text or "")})
    return hits


def _title(product: dict) -> str:
    return str(product.get("title") or "").strip()


def _val(attrs: dict[str, dict], key: str) -> str:
    return str((attrs.get(key) or {}).get("value") or "").strip()


def build_prompt(template_key: str, product: dict, attrs: dict[str, dict]) -> str:
    title = _title(product)
    dim = _val(attrs, "dimension")
    material = _val(attrs, "material")
    capacity = _val(attrs, "capacity")
    weight = _val(attrs, "weight")

    if template_key == "main":
        return (
            f"Studio e-commerce hero photo of a {title}. Product only, centered on a seamless warm-white "
            "background, soft diffused key light from upper left, gentle contact shadow. True-to-life "
            "material texture, clean edges, no props, no people, no text overlay, no logo, no watermark. "
            "Square composition with 8% margin around the product."
        )
    if template_key == "scene":
        return (
            f"Staged interior set for a {title}, built in a studio (clearly a composite set, not a customer photo "
            "and not a real home). Neat entryway corner: warm white wall, light oak floor, one neutral plant pot "
            f"out of focus. Product occupies 55% of the frame; keep its proportions consistent with the real "
            f"dimensions {dim}. Soft daylight, no people, no brand logos, no text overlay, no watermark."
        )
    if template_key == "detail":
        return (
            f"Extreme macro detail of a {title}, focusing on {material} texture: weave grain, edge stitching, "
            "panel thickness and surface finish under raking light. Shallow depth of field, neutral warm-grey "
            "background, no hands, no props with logos, no text overlay, no watermark. Do not exaggerate "
            "material qualities."
        )
    if template_key == "size":
        return (
            f"Clean specification line drawing of a {title}: front view silhouette drawn to scale with dimension "
            f"callouts reading exactly '{dim}'. Thin charcoal lines on warm white background, small sans-serif "
            "centimeter labels, no decorations, no people, no text other than the dimension labels, no watermark."
        )
    if template_key == "compare":
        return (
            f"Specification chart for a {title} with two variants placed side by side, labeled with real values "
            f"capacity {capacity} and dimensions {dim}. Simple line-art silhouettes drawn to scale on a neutral "
            "warm-white background, small clean labels, no transformation or result-comparison imagery, no people, no brand marks, "
            "no watermark."
        )
    raise ValueError(f"未知模板：{template_key}")


def filename(product_id: int, template_key: str, platform: str) -> str:
    template = TEMPLATE_BY_KEY[template_key]
    ratio = platform.replace(":", "x")
    return f"p{int(product_id):03d}_{template['seq']:02d}_{template_key}_{ratio}.png"


def ratio_size(platform: str) -> tuple[int, int]:
    if platform not in RATIO_SIZES:
        raise ValueError(f"比例只能是 1:1 / 9:16，收到 {platform}")
    return RATIO_SIZES[platform]


def describe() -> list[dict]:
    return [
        {
            "key": t["key"], "label": t["label"], "seq": t["seq"], "ratios": list(t["ratios"]),
            "required": [{"field": f, "label": FIELD_LABELS.get(f, f)} for f in t["required"]],
            "spec": t["spec"], "purpose": t["purpose"],
        }
        for t in TEMPLATES
    ]


def normalize_platform(raw: str | None) -> str:
    text = (raw or "1:1").strip().replace("x", ":").replace("X", ":").replace("：", ":")
    if text in ("1:1", "1：1"):
        return "1:1"
    if text in ("9:16", "9：16"):
        return "9:16"
    if text in ("1x1", "1X1"):
        return "1:1"
    raise ValueError("平台规格只支持 1:1 与 9:16")


def template_list_json() -> str:
    return json.dumps(describe(), ensure_ascii=False)


def sanitize(value: str, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", value or "").strip()[:limit]
