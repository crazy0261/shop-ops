"""完整度评分：按类目模板算必填字段覆盖率（0-100）+ 缺失清单。

模板在 config/category_templates.json；只数"必填"，不把可选字段算进分母。
空值一律算缺；不拿 0、"未知"、行业均值充数。
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from config import settings


@lru_cache(maxsize=1)
def _config() -> dict:
    path = settings.ROOT / "config" / "category_templates.json"
    return json.loads(path.read_text(encoding="utf-8"))


def labels() -> dict:
    return dict(_config().get("labels") or {})


def describe() -> dict:
    cfg = _config()
    label_map = cfg.get("labels") or {}
    out_templates = []
    for key, template in (cfg.get("templates") or {}).items():
        out_templates.append({
            "id": key,
            "label": template.get("label") or key,
            "match": template.get("match") or [],
            "required": [
                {"key": field, "label": label_map.get(field, field)}
                for field in template.get("required") or []
            ],
        })
    return {"default": cfg.get("default"), "templates": out_templates}


def pick_template(category_path: str | None, category_id: str | None = None) -> dict:
    text = f"{category_path or ''} {category_id or ''}".lower()
    templates = _config().get("templates") or {}
    if text.strip():
        hits: list[tuple[int, str, dict]] = []
        for key, template in templates.items():
            matched = [keyword for keyword in template.get("match") or [] if keyword.lower() in text]
            if matched:
                # 命中越多、关键词越长越具体：避免"汽车用品/车载收纳"被"收纳"抢走
                hits.append((sum(len(keyword) for keyword in matched), key, template))
        if hits:
            hits.sort(key=lambda item: item[0], reverse=True)
            best = hits[0][2]
            return {"id": hits[0][1], "label": best.get("label") or hits[0][1], "required": list(best.get("required") or [])}
    default_key = _config().get("default") or "home"
    template = templates.get(default_key) or {"label": default_key, "required": ["title", "cost_cny", "weight_g", "dims", "category_id", "main_image"]}
    return {"id": default_key, "label": template.get("label") or default_key, "required": list(template.get("required") or [])}


def evaluate(product: dict, fields: dict[str, dict], image_count: int) -> dict:
    template = pick_template(product.get("category_path"), product.get("category_id"))
    label_map = labels()
    missing: list[str] = []

    for key in template["required"]:
        if not _covered(key, product, fields, image_count):
            missing.append(key)

    total = len(template["required"]) or 1
    covered = total - len(missing)
    score = int(round(covered * 100 / total))
    return {
        "score": score,
        "covered": covered,
        "required_total": total,
        "template_id": template["id"],
        "template_label": template["label"],
        "required": template["required"],
        "missing": missing,
        "missing_labels": [label_map.get(key, key) for key in missing],
    }


def _covered(key: str, product: dict, fields: dict[str, dict], image_count: int) -> bool:
    if key == "title":
        return bool((product.get("title") or "").strip())
    if key == "cost_cny":
        try:
            return Decimal(str(product.get("cost_cny") or "0")) > 0
        except (InvalidOperation, TypeError, ValueError):
            return False
    if key == "weight_g":
        try:
            return int(product.get("weight_g") or 0) > 0
        except (TypeError, ValueError):
            return False
    if key == "dims":
        dims = _load_dims(product.get("dims_json"))
        return all(int(dims.get(name) or 0) > 0 for name in ("length_mm", "width_mm", "height_mm"))
    if key == "category_id":
        return bool((product.get("category_id") or "").strip())
    if key == "main_image":
        return int(image_count or 0) > 0
    field = fields.get(key) or {}
    return bool(str(field.get("value") or "").strip())


def _load_dims(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}
