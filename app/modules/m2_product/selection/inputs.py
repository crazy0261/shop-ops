"""把 products / product_fields / m2_market_inputs 拼成一份"可解释输入快照"。

每个值都带 source：
- product / field  → G1 档案（真实来源，产品字段里有 source）
- demo             → G2 演示夹具（is_test=1，页面与回执都标注）
- default          → 契约允许的默认区间上限（缺数据时用，标"待补"）
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from core import db
from core.errors import NotFound
from core.workspace import current_workspace
from modules.m2_product.selection import store


def dec(value, default: Decimal | None = None) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return default
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return default


def load_product(product_id: int, workspace_id: str | None = None) -> dict:
    ws = workspace_id or current_workspace()
    row = db.query_one(
        "SELECT * FROM products WHERE id = ? AND workspace_id = ?", (product_id, ws)
    )
    if not row:
        raise NotFound(
            f"商品不存在或不属于当前工作区：#{product_id}",
            "回商品档案确认 ID；跨工作区要在请求头 X-Workspace-Id 里指定",
            code="E_PRODUCT_NOT_FOUND",
        )
    return row


def load_fields(product_id: int, workspace_id: str | None = None) -> dict[str, dict]:
    ws = workspace_id or current_workspace()
    rows = db.query(
        "SELECT key, value, source, confidence, updated_at FROM product_fields "
        "WHERE workspace_id = ? AND product_id = ? ORDER BY id",
        (ws, product_id),
    )
    out: dict[str, dict] = {}
    for row in rows:
        if row["key"] not in out:
            out[row["key"]] = {
                "value": row["value"],
                "source": row["source"],
                "confidence": row["confidence"],
                "updated_at": row["updated_at"],
            }
    return out


def parse_dims(product: dict) -> tuple[dict | None, str | None]:
    raw = product.get("dims_json")
    if not raw:
        return None, "dims_json 为空"
    try:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        return None, "dims_json 不是合法 JSON"
    # 口径 A：l/w/h（cm，G2 演示种子）
    if all(k in data for k in ("l", "w", "h")):
        out = {}
        for key in ("l", "w", "h"):
            value = dec(data.get(key))
            if value is None or value <= 0:
                return None, f"dims_json 缺 {key}"
            out[key] = value
        return out, None
    # 口径 B：length_mm / width_mm / height_mm（G1 导入的毫米口径）
    if all(k in data for k in ("length_mm", "width_mm", "height_mm")):
        out = {}
        for short, key in (("l", "length_mm"), ("w", "width_mm"), ("h", "height_mm")):
            value = dec(data.get(key))
            if value is None or value <= 0:
                return None, f"dims_json 缺 {key}"
            out[short] = value / Decimal("10")
        return out, None
    return None, "dims_json 既不是 l/w/h(cm) 也不是 length_mm/width_mm/height_mm"


def snapshot(product_id: int, workspace_id: str | None = None) -> dict:
    ws = workspace_id or current_workspace()
    product = load_product(product_id, ws)
    fields = load_fields(product_id, ws)
    market = store.get_market_inputs(product_id, ws)
    return {
        "workspace_id": ws,
        "product": product,
        "fields": fields,
        "market": market,
        "is_demo": bool(product.get("is_test")),
    }
