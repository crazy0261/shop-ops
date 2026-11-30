"""B2B 上架规则内核：文案闸门、属性闸门、标题拼装（纯函数）。"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

LISTING_STATUSES = (
    "draft", "prechecked", "ready", "submitted", "online", "rejected", "paused",
)
QUEUE_STATUSES = ("needs_work", "queued", "uploading", "listed", "failed", "paused")
INTERVALS = (10, 20, 30, 60)

COUNTRY_LANGUAGE = {"US": "en", "UK": "en", "CA": "en"}
SENSITIVE_ATTRS = {"weight_g", "dimensions", "material", "capacity", "voltage", "certification", "load_bearing_kg"}
SENSITIVE_MIN_CONFIDENCE = 0.60

ABSOLUTE_TERMS = ("best", "#1", "100%", "guaranteed", "最好", "全网最低", "第一")
MEDICAL_TERMS = ("cures", "treats", "治疗", "抗菌", "消炎")
BRAND_IP_TERMS = ("nike", "apple", "disney", "迪士尼", "耐克", "阿迪达斯")
CHINESE_PATTERN = re.compile(r"[一-鿿]")


def country_language(country: str | None) -> str | None:
    if country is None:
        return None
    return COUNTRY_LANGUAGE.get(country.strip().upper())


def build_title(base: str, color: str | None = None, material: str | None = None, limit: int = 255) -> str:
    title = " ".join(part for part in (base.strip(), color, material) if part)
    if len(title) <= limit:
        return title
    return title[:limit].rstrip()


def copy_gate(text: str | None, language: str | None) -> list[str]:
    """R-07 文案闸门：语言匹配、绝对化、医疗功效、品牌 IP。"""
    if text is None or text.strip() == "":
        return []
    reasons: list[str] = []
    lowered = text.lower()
    if language == "en" and CHINESE_PATTERN.search(text):
        reasons.append("非中文市场不得出现中文字符")
    for term in ABSOLUTE_TERMS:
        if term in lowered:
            reasons.append(f"命中绝对化用语：{term}")
    for term in MEDICAL_TERMS:
        if term in lowered:
            reasons.append(f"命中医疗功效：{term}")
    for term in BRAND_IP_TERMS:
        if term in lowered:
            reasons.append(f"命中品牌 IP：{term}")
    return reasons


def attribute_gate(attributes: Mapping[str, Mapping]) -> list[str]:
    """R-08 属性闸门：必须有来源；敏感参数不得由模型生成且置信度 ≥0.60。"""
    reasons: list[str] = []
    for key, attr in attributes.items():
        source = attr.get("source")
        value = attr.get("value")
        if value is None or str(value).strip() == "":
            continue
        if source is None or str(source).strip() == "":
            reasons.append(f"{key} 没有来源")
            continue
        if source == "model" and key in SENSITIVE_ATTRS:
            reasons.append(f"{key} 是敏感参数，不能由模型生成")
            continue
        if key in SENSITIVE_ATTRS:
            confidence = attr.get("confidence")
            if confidence is None or float(confidence) < SENSITIVE_MIN_CONFIDENCE:
                reasons.append(f"{key} 置信度低于 0.60")
    return reasons


def gate_passes(violations: Sequence[str]) -> bool:
    return len(violations) == 0
