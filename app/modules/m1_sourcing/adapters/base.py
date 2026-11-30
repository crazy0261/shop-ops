"""货源适配器基座：三种货源进来，一套字段出去。

契约（2B 派活包 W3.1）：统一接口 `fetch(ref) -> RawProduct`；
自有货盘/ERP 是一次多行，所以另留批量入口 `fetch_many(ref) -> list[RawProduct]`，
默认实现就是 `[fetch(ref)]`，单条货源（1688 链接）不用改。

硬规则：
- 抓不到就是 None / 空列表，并写进 `missing`；不许用 0、"未知"、"行业均值"充数。
- 金额用 DECIMAL 字符串，不转 float。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from core.errors import AppError

SOURCE_TYPES = ("1688", "own", "erp", "manual", "pod")
BASE_REQUIRED = ("title", "cost_cny", "weight_g", "dims")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


class SourcingError(AppError):
    code = "E_SRC"
    http_status = 400


class SourcingUnavailable(SourcingError):
    """货源不可达/无权限：明确说原因，绝不返回编造数据。"""

    code = "E_SRC_UNAVAILABLE"
    http_status = 503


class SourcingEmpty(SourcingError):
    code = "E_SRC_EMPTY"
    http_status = 404


# ---------------------------------------------------------------- 解析工具

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_WEIGHT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|千克|公斤|g|克|斤)", re.I)
_EMPTY_VALUES = {"", "-", "—", "/", "nan", "none", "null", "未知", "无", "待定"}


def clean(value: Any) -> str | None:
    """空白/占位符一律视为空，不做任何猜测。"""
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in _EMPTY_VALUES:
        return None
    return text or None


def decimal_str(value: Any) -> str | None:
    """转 DECIMAL 字符串（两位小数）。区间价取最低价，原值另存属性。

    "¥12.80" / "12.8-18.9" / "12,80" 都能取到第一个数；取不到返回 None。
    """
    text = clean(value)
    if text is None:
        return None
    text = text.replace(",", "").replace("，", "").replace("¥", "").replace("￥", "")
    match = _NUM_RE.search(text)
    if not match:
        return None
    try:
        amount = Decimal(match.group()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None
    if amount <= 0:
        return None
    return f"{amount:.2f}"


def weight_g(value: Any) -> int | None:
    """重量转克。"1.2kg"→1200；"350g"→350；裸数字按克。0 或负数视为缺。"""
    text = clean(value)
    if text is None:
        return None
    text = text.replace(",", "").replace("，", "")
    try:
        number = float(text)
        grams = int(round(number))
    except ValueError:
        match = _WEIGHT_RE.search(text)
        if not match:
            return None
        number = float(match.group(1))
        unit = match.group(2).lower()
        if unit in {"kg", "千克", "公斤"}:
            grams = int(round(number * 1000))
        elif unit == "斤":
            grams = int(round(number * 500))
        else:
            grams = int(round(number))
    return grams if grams > 0 else None


def int_or_none(value: Any) -> int | None:
    """整数解析；空/0/负数/看不懂一律 None（0 不冒充未知库存）。"""
    text = clean(value)
    if text is None:
        return None
    text = text.replace(",", "").replace("，", "")
    try:
        number = int(float(text))
    except ValueError:
        match = _NUM_RE.search(text)
        if not match:
            return None
        number = int(float(match.group()))
    return number if number > 0 else None


def rate_or_none(value: Any) -> float | None:
    """比率解析：支持 0.32 / 32% / 32；越界或空返回 None，不补默认分。"""
    text = clean(value)
    if text is None:
        return None
    percent = text.endswith("%")
    text = text.rstrip("%").replace(",", "")
    try:
        number = float(text)
    except ValueError:
        return None
    if percent or number > 1:
        number = number / 100.0
    return round(number, 4) if 0 <= number <= 1 else None


def bool_tri(value: Any) -> int | None:
    """三态布尔：1/0/None；空或看不懂不默认 0。"""
    text = clean(value)
    if text is None:
        return None
    lowered = str(text).lower()
    if lowered in {"1", "true", "yes", "y", "是", "支持", "可", "能"}:
        return 1
    if lowered in {"0", "false", "no", "n", "否", "不支持", "不可", "不能"}:
        return 0
    return None


def price_ladder(value: Any) -> list[dict]:
    """阶梯价统一成 [{min_qty,max_qty,price}]，price 为 DECIMAL 字符串。

    接受 list[dict] / JSON 字符串 / "1-10:12.80;11-100:11.50"。
    解析不出就返回 []，不拿单一价冒充阶梯价。
    """
    if value in (None, ""):
        return []
    raw = value
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("[") or text.startswith("{"):
            try:
                import json as _json
                raw = _json.loads(text)
            except (ValueError, TypeError):
                return []
        else:
            out: list[dict] = []
            for item in __import__("re").split(r"[;；]+", text):
                if not item.strip():
                    continue
                m = __import__("re").search(r"(\d+)\s*[-~至]\s*(\d+)?\s*[:：]\s*([0-9.,]+)", item)
                if not m:
                    continue
                price = decimal_str(m.group(3))
                if not price:
                    continue
                out.append({"min_qty": int(m.group(1)), "max_qty": int(m.group(2)) if m.group(2) else None, "price": price})
            return out
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        min_qty = int_or_none(item.get("min_qty") or item.get("min") or item.get("begin") or item.get("start"))
        max_qty = int_or_none(item.get("max_qty") or item.get("max") or item.get("end"))
        price = decimal_str(item.get("price") or item.get("unit_price") or item.get("value"))
        if min_qty is None or price is None:
            continue
        out.append({"min_qty": min_qty, "max_qty": max_qty, "price": price})
    out.sort(key=lambda x: x["min_qty"])
    return out


def _unit_factor(unit: str | None, assume: str) -> float:
    unit = (unit or assume or "mm").lower()
    if unit in {"m", "米"}:
        return 1000.0
    if unit in {"cm", "厘米", "公分"}:
        return 10.0
    return 1.0


_DIMS_CLEAN_RE = re.compile(r"[*×xX,，、/ ]+")
_DIMS_UNIT_RE = re.compile(r"(mm|cm|m|毫米|厘米|米)\s*$", re.I)


def dims_mm(value: Any, assume_unit: str = "mm") -> dict | None:
    """尺寸统一成毫米：{length_mm,width_mm,height_mm}。

    支持 "60*40*30cm" / "600×400×300" / dict{length,width,height,unit}。
    三个数缺一不可，缺或解析不出就 None（不猜）。
    """
    if value in (None, ""):
        return None
    if isinstance(value, dict):
        unit = str(value.get("unit") or assume_unit)
        factor = _unit_factor(unit, assume_unit)
        keys = (("length_mm", "length", "l", "长"), ("width_mm", "width", "w", "宽"), ("height_mm", "height", "h", "高"))
        parts: list[float] = []
        for names in keys:
            raw = next((value[k] for k in names if k in value), None)
            number = decimal_str(raw)
            if number is None:
                return None
            parts.append(float(number) * factor)
        return _dims_result(parts)

    text = clean(value)
    if text is None:
        return None
    unit_match = _DIMS_UNIT_RE.search(text)
    unit = unit_match.group(1) if unit_match else assume_unit
    if unit_match:
        text = text[: unit_match.start()]
    numbers = _NUM_RE.findall(text)
    if len(numbers) < 3:
        return None
    factor = _unit_factor(unit, assume_unit)
    parts = [float(n) for n in numbers[:3]]
    return _dims_result([p * factor for p in parts])


def _dims_result(parts: list[float]) -> dict | None:
    if any(p <= 0 for p in parts):
        return None
    return {
        "length_mm": int(round(parts[0])),
        "width_mm": int(round(parts[1])),
        "height_mm": int(round(parts[2])),
    }


def looks_like_url(text: str | None) -> bool:
    return bool(text) and str(text).lower().startswith(("http://", "https://"))


# ---------------------------------------------------------------- 统一数据结构

@dataclass
class RawImage:
    """一张货源图。本地路径或远程 URL 二选一，origin/license_note 必填。"""

    path: str | None = None
    url: str | None = None
    origin: str = "own"
    license_note: str = ""
    name: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "url": self.url,
            "origin": self.origin,
            "license_note": self.license_note,
            "name": self.name,
        }


@dataclass
class RawProduct:
    source_type: str
    source_ref: str
    title: str | None = None
    title_en: str | None = None
    detail_url: str | None = None
    category_path: str | None = None
    category_id: str | None = None
    cost_cny: str | None = None
    weight_g: int | None = None
    dims: dict | None = None
    attrs: dict[str, str] = field(default_factory=dict)
    attr_confidence: dict[str, float] = field(default_factory=dict)
    images: list[RawImage] = field(default_factory=list)
    skus: list[dict] = field(default_factory=list)
    variants: list[dict] = field(default_factory=list)
    shipping_from: str | None = None
    supplier_id: str | None = None
    supplier_name: str | None = None
    supplier: dict = field(default_factory=dict)
    price_ladder: list[dict] = field(default_factory=list)
    price_min: str | None = None
    price_max: str | None = None
    moq: int | None = None
    stock: int | None = None
    stock_json: dict = field(default_factory=dict)
    freight: dict = field(default_factory=dict)
    packaging: str | None = None
    pack_qty: int | None = None
    video_url: str | None = None
    price_note: str | None = None
    source_mode: str = "fixture"
    collected_at: str | None = None
    fields_source: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    adapter_note: str = ""

    def finalize(self, extra_missing: list[str] | None = None) -> "RawProduct":
        missing: list[str] = []
        if not clean(self.title):
            missing.append("title")
        if not self.cost_cny:
            missing.append("cost_cny")
        if self.weight_g is None:
            missing.append("weight_g")
        if not self.dims:
            missing.append("dims")
        if not self.images:
            missing.append("images")
        # ch5 的货盘必填项：缺就显式记录，不用 0 或默认值补
        if not self.price_ladder:
            missing.append("price_ladder")
        if self.moq is None:
            missing.append("moq")
        if self.stock is None:
            missing.append("stock")
        if not self.shipping_from:
            missing.append("ship_from")
        for key in extra_missing or []:
            missing.append(key)
        self.missing = sorted(set(missing))
        if not self.price_min and self.price_ladder:
            prices = [item["price"] for item in self.price_ladder if item.get("price")]
            if prices:
                self.price_min = min(prices)
                self.price_max = max(prices)
        if not self.cost_cny and self.price_ladder:
            self.cost_cny = min((item["price"] for item in self.price_ladder if item.get("price")), default=None)
        return self

    def to_dict(self) -> dict:
        return {
            "source_type": self.source_type,
            "source_ref": self.source_ref,
            "title": self.title,
            "title_en": self.title_en,
            "detail_url": self.detail_url,
            "category_path": self.category_path,
            "category_id": self.category_id,
            "cost_cny": self.cost_cny,
            "weight_g": self.weight_g,
            "dims": self.dims,
            "attrs": self.attrs,
            "attr_confidence": self.attr_confidence,
            "images": [img.to_dict() for img in self.images],
            "skus": self.skus,
            "variants": self.variants,
            "shipping_from": self.shipping_from,
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier_name,
            "supplier": self.supplier,
            "price_ladder": self.price_ladder,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "moq": self.moq,
            "stock": self.stock,
            "stock_json": self.stock_json,
            "freight": self.freight,
            "packaging": self.packaging,
            "pack_qty": self.pack_qty,
            "video_url": self.video_url,
            "price_note": self.price_note,
            "source_mode": self.source_mode,
            "collected_at": self.collected_at,
            "fields_source": self.fields_source,
            "missing": self.missing,
            "adapter_note": self.adapter_note,
        }

    def to_offer_row(self) -> dict:
        """预览/候选池共用的一行；金额/重量/尺寸全都是可空的原始语义。"""
        return {
            "offer_id": self.source_ref,
            "detail_url": self.detail_url,
            "title": self.title,
            "title_en": self.title_en,
            "category_path": self.category_path,
            "category_id": self.category_id,
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier_name,
            "supplier": self.supplier,
            "price_ladder": self.price_ladder,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "currency": "CNY",
            "moq": self.moq,
            "stock": self.stock,
            "stock_json": self.stock_json,
            "freight": self.freight,
            "weight_g": self.weight_g,
            "dims": self.dims,
            "ship_from": self.shipping_from,
            "packaging": self.packaging,
            "pack_qty": self.pack_qty,
            "video_url": self.video_url,
            "price_note": self.price_note,
            "source_mode": self.source_mode,
            "collected_at": self.collected_at,
            "attributes": self.attrs,
            "images": [img.to_dict() for img in self.images],
            "variants": self.variants,
            "missing": self.missing,
            "adapter_note": self.adapter_note,
        }


# ---------------------------------------------------------------- 适配器接口

class BaseAdapter:
    name = ""
    label = ""
    source_type = ""
    capabilities: tuple[str, ...] = ()
    note = ""

    def describe(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "source_type": self.source_type,
            "capabilities": list(self.capabilities),
            "note": self.note,
        }

    def fetch(self, ref: Any) -> RawProduct:
        raise NotImplementedError

    def fetch_many(self, ref: Any) -> list[RawProduct]:
        return [self.fetch(ref)]

    def search_by_image(self, path: str) -> dict:
        """无权限时返回空 + 明确提示；绝不造候选。"""
        return {
            "available": False,
            "candidates": [],
            "reason": f"{self.label or self.name} 未配置图搜权限，按契约返回空，不造数据",
            "requested_path": path,
        }
