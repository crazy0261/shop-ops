"""供应商五项评分（参考包 ch5.5 / ch7.6）。

- 独立计算，不并入选品总分；只进 `selection_cards.scores_json.supplier` 和页面单独一栏；
- 每个子项带 value / score / weight / source；缺失就是 unknown=50，不拿行业均值冒充；
- 演示夹具的供应商值全部来自 `demo` 字段，页面显式标注「演示供应商数据」。
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from modules.m2_product.selection import inputs as sel_inputs

WEIGHTS = {
    "repeat_rate": 30,
    "rating": 25,
    "ship_48h": 15,
    "moq": 15,
    "cross_border": 15,
}

LABELS = {
    "repeat_rate": "回头率",
    "rating": "店铺评分",
    "ship_48h": "发货时效",
    "moq": "起批友好度",
    "cross_border": "跨境/代发",
}


def _raw(fields: dict, key: str, fallback=None):
    item = fields.get(key) or {}
    value = item.get("value")
    if value in (None, ""):
        return fallback
    return value


def _source(fields: dict, key: str) -> str:
    return (fields.get(key) or {}).get("source") or "missing"


def _truthy(value) -> bool | None:
    if value in (None, ""):
        return None
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "48h", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return None


def _dec(value, fallback=None):
    if value in (None, ""):
        return fallback
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return fallback


def _item(key: str, value, score: float, formula: str, source: str, unknown: bool = False,
          note: str = "") -> dict:
    return {
        "key": key,
        "label": LABELS[key],
        "value": None if value is None else str(value),
        "score": round(max(0.0, min(100.0, score)), 1),
        "weight": WEIGHTS[key],
        "formula": formula,
        "source": source,
        "unknown": bool(unknown),
        "note": note,
    }


def compute(fields: dict, is_demo: bool = False) -> dict:
    """返回总分、五项分解和展示标签。"""
    items: list[dict] = []
    demo_used = False
    unknown_count = 0

    # 1) 回头率 30%
    raw_repeat = _raw(fields, "supplier_repeat_rate")
    repeat = _dec(raw_repeat)
    if repeat is None:
        score = 50.0
        unknown = True
        source = "missing"
        value = None
    else:
        if repeat <= 1:
            repeat = repeat * 100
        score = float(repeat)
        unknown = False
        source = _source(fields, "supplier_repeat_rate")
        value = raw_repeat
        demo_used = demo_used or source == "demo"
    if unknown:
        unknown_count += 1
    items.append(_item("repeat_rate", value, score,
                       f"回头率 {value if value is not None else '未录入'} 归一化到 0–100；缺值记 50",
                       source, unknown, "无值记 50 分并标 unknown" if unknown else ""))

    # 2) 店铺评分 25%
    raw_rating = _raw(fields, "supplier_rating")
    rating = _dec(raw_rating)
    if rating is None:
        score = 50.0
        unknown = True
        source = "missing"
        value = None
        unknown_count += 1
    else:
        score = float(rating / Decimal("5") * 100)
        unknown = False
        source = _source(fields, "supplier_rating")
        value = raw_rating
        demo_used = demo_used or source == "demo"
    items.append(_item("rating", value, score,
                       f"店铺评分 {value if value is not None else '未录入'}/5 × 100；缺值记 50",
                       source, unknown))

    # 3) 发货时效 15%
    raw_ship = _raw(fields, "supplier_ship_48h")
    ship = _truthy(raw_ship)
    if ship is None:
        score = 50.0
        unknown = True
        source = "missing"
        value = None
        unknown_count += 1
    else:
        score = 100.0 if ship else 70.0
        unknown = False
        source = _source(fields, "supplier_ship_48h")
        value = raw_ship
        demo_used = demo_used or source == "demo"
    items.append(_item("ship_48h", value, score,
                       "48h 发货 100；普通发货 70；未知 50",
                       source, unknown))

    # 4) 起批友好度 15%
    raw_moq = _raw(fields, "supplier_moq")
    moq = _dec(raw_moq)
    if moq is None:
        score = 50.0
        unknown = True
        source = "missing"
        value = None
        unknown_count += 1
    else:
        if moq <= 2:
            score = 100.0
        elif moq <= 10:
            score = 80.0
        elif moq <= 50:
            score = 60.0
        else:
            score = 40.0
        unknown = False
        source = _source(fields, "supplier_moq")
        value = raw_moq
        demo_used = demo_used or source == "demo"
    items.append(_item("moq", value, score,
                       "MOQ ≤2 100；≤10 80；≤50 60；>50 40；缺值 50",
                       source, unknown))

    # 5) 跨境/代发 15%
    raw_dropship = _raw(fields, "supplier_dropship")
    raw_cross = _raw(fields, "supplier_cross_border")
    dropship = _truthy(raw_dropship)
    cross = _truthy(raw_cross)
    if dropship is None and cross is None:
        score = 50.0
        unknown = True
        source = "missing"
        value = None
        unknown_count += 1
    else:
        score = 100.0 if (dropship and cross) else 70.0 if (dropship or cross) else 40.0
        unknown = False
        source = " / ".join(filter(None, [_source(fields, "supplier_dropship")
                                          if raw_dropship is not None else "",
                                          _source(fields, "supplier_cross_border")
                                          if raw_cross is not None else ""])) or "missing"
        value = f"dropship={raw_dropship}; cross_border={raw_cross}"
        demo_used = demo_used or "demo" in source
    items.append(_item("cross_border", value, score,
                       "跨境+代发 100；其一 70；都没有 40；未知 50",
                       source, unknown))

    total = round(sum(i["score"] * i["weight"] for i in items) / 100, 1)
    if total >= 80:
        grade = "stable"
        grade_label = "稳定供应"
    elif total >= 60:
        grade = "usable"
        grade_label = "可用"
    elif total >= 45:
        grade = "cautious"
        grade_label = "谨慎"
    else:
        grade = "avoid"
        grade_label = "不建议"

    flags = []
    if total < 60:
        flags.append("谨慎")
    if total < 45:
        flags.append("不建议")
    if unknown_count:
        flags.append(f"{unknown_count} 项未知按 50 分计")
    if demo_used:
        flags.append("演示供应商数据")
    if (_truthy(raw_dropship) and _truthy(raw_cross)):
        direct = True
    else:
        direct = False
    if direct:
        flags.append("可直发")

    return {
        "total": total,
        "grade": grade,
        "grade_label": grade_label,
        "items": items,
        "weights": WEIGHTS,
        "unknown_count": unknown_count,
        "demo": demo_used or bool(is_demo),
        "flags": flags,
        "note": ("演示供应商数据，非真实调研；只作流程联调" if is_demo or demo_used
                 else ("供应商五项有未知项：按未知=50 计，不冒充真实评分" if unknown_count
                       else "供应商评分来自 product_fields，与选品总分分开计算")),
    }
