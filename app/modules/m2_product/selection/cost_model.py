"""W5 成本模型：采购 + 头程 + 佣金 + 履约 + 广告 + 退货损耗 → 落地成本 / 保本售价。

硬规则：
- 采购价缺失 = 无法算保本价（采购价没有"默认区间"，绝不用行业均值顶）；
- 头程/履约/佣金/广告/退货缺失时可以用默认区间上限，但必须标 default + est；
- 缺市场价最高只能判"观察"；缺采购价不出分（blocked_reason），不猜价；
- 每个数字都返回 formula + inputs（含 source），前端点开就能核对。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from modules.m2_product.selection import inputs as sel_inputs
from modules.m2_product.selection import rates
from modules.m3_listing import categories

ENGINE_VERSION = "w5-2.0"


def q(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(rates.MONEY, rounding=ROUND_HALF_UP))


def _src(is_demo: bool) -> str:
    return "demo" if is_demo else "product"


def build(snapshot: dict) -> dict:
    product = snapshot["product"]
    fields = snapshot["fields"]
    market = snapshot["market"]
    is_demo = bool(snapshot.get("is_demo"))

    missing: list[str] = []
    defaults: list[str] = []
    demo_inputs: list[str] = []

    def mark_demo(label: str) -> None:
        if is_demo:
            demo_inputs.append(label)

    # ---------------- 采购价 ----------------
    cost_raw = product.get("cost_cny")
    cost_cny = sel_inputs.dec(cost_raw)
    if cost_cny is None or cost_cny <= 0:
        missing.append("cost_cny（采购价）")
        cost_cny = None
        purchase_item = {
            "key": "purchase", "label": "采购价", "amount": None, "currency": "USD",
            "formula": "cost_cny ÷ 汇率", "inputs": [{"key": "cost_cny", "value": cost_raw, "source": "missing"}],
            "status": "missing", "source": "missing", "estimated": False,
        }
    else:
        mark_demo("cost_cny")
        purchase_item = {
            "key": "purchase", "label": "采购价", "amount": q(cost_cny / rates.FX_USD_CNY), "currency": "USD",
            "formula": f"{cost_cny} CNY ÷ {rates.FX_USD_CNY}",
            "inputs": [{"key": "cost_cny", "value": str(cost_raw), "source": _src(is_demo)}],
            "status": "ok", "source": _src(is_demo), "estimated": False,
        }

    # ---------------- 重量 / 尺寸 → 计费重 ----------------
    weight_g = sel_inputs.dec(product.get("weight_g"))
    weight_source = _src(is_demo)
    if weight_g is None or weight_g <= 0:
        weight_g = rates.DEFAULT_WEIGHT_G
        weight_source = "default"
        defaults.append("weight_g（重量，按默认上限 1000g）")
        mark_demo("weight_g")
    else:
        mark_demo("weight_g")

    dims, dims_reason = sel_inputs.parse_dims(product)
    dims_source = _src(is_demo)
    if dims is None:
        dims = dict(rates.DEFAULT_DIMS_CM)
        dims_source = "default"
        defaults.append(f"dims_json（尺寸，{dims_reason or '缺失'}，按默认上限 30×20×15cm）")
        mark_demo("dims_json")

    actual_kg = weight_g / Decimal("1000")
    volumetric_kg = (dims["l"] * dims["w"] * dims["h"]) / rates.VOLUMETRIC_DIVISOR
    chargeable_kg = max(actual_kg, volumetric_kg)

    # ---------------- 头程 ----------------
    first_leg_rmb = chargeable_kg * rates.first_leg_rmb_per_kg(chargeable_kg)
    first_leg_usd = first_leg_rmb / rates.FX_USD_CNY
    first_leg_item = {
        "key": "first_leg", "label": "头程", "amount": q(first_leg_usd), "currency": "USD",
        "formula": f"计费重 {chargeable_kg.quantize(Decimal('0.01'))}kg × ¥{rates.first_leg_rmb_per_kg(chargeable_kg)}/kg ÷ {rates.FX_USD_CNY}",
        "inputs": [
            {"key": "weight_g", "value": str(weight_g), "source": weight_source},
            {"key": "dims_cm", "value": f"{dims['l']}×{dims['w']}×{dims['h']}", "source": dims_source},
            {"key": "chargeable_kg", "value": str(chargeable_kg.quantize(Decimal('0.01'))), "source": "computed"},
            {"key": "first_leg_rate", "value": f"¥{rates.first_leg_rmb_per_kg(chargeable_kg)}/kg", "source": "default"},
        ],
        "status": "default" if dims_source == "default" or weight_source == "default" else "ok",
        "source": "rates:first_leg" if dims_source != "default" and weight_source != "default" else "default",
        "estimated": True,
        "note": "头程档位为默认区间上限；有物流报价后替换",
    }

    # ---------------- 履约 ----------------
    fulfill_usd = rates.fulfillment_usd(chargeable_kg)
    fulfill_item = {
        "key": "last_mile", "label": "尾程", "amount": q(fulfill_usd), "currency": "USD",
        "formula": f"计费重 {chargeable_kg.quantize(Decimal('0.01'))}kg 对应档位",
        "inputs": [{"key": "last_mile_rate", "value": f"${fulfill_usd}/单", "source": "default"}],
        "status": "default", "source": "rates:last_mile", "estimated": True,
        "note": "履约/尾程档位为默认区间上限，含拣货与尾程",
    }

    # ---------------- 市场价与比例费率 ----------------
    market_raw = (market.get("market_price") or {}).get("value")
    market_price = sel_inputs.dec(market_raw)
    market_source = (market.get("market_price") or {}).get("source") or "missing"
    if market_price is None or market_price <= 0:
        missing.append("market_price（市场价）")
        market_price = None
    elif market_source == "demo":
        demo_inputs.append("market_price")

    referral, referral_source = categories.referral_rate(product.get("category_id"), "US")
    referral_rate = Decimal(str(referral))
    ad_rate = rates.DEFAULT_AD_RATE
    return_rate = rates.DEFAULT_RETURN_RATE
    variable_rate = referral_rate + ad_rate + return_rate

    def pct_item(key: str, label: str, rate: Decimal, formula_source: str, source: str) -> dict:
        if market_price is None:
            amount = None
            status = "missing"
        else:
            amount = q(market_price * rate)
            status = "ok"
        return {
            "key": key, "label": label, "amount": amount, "currency": "USD",
            "formula": f"市场价 {market_price if market_price is not None else '待补'} × {rate}（{formula_source}）",
            "inputs": [
                {"key": "market_price", "value": str(market_raw) if market_raw else None, "source": market_source},
                {"key": f"{key}_rate", "value": str(rate), "source": source},
            ],
            "status": status,
            "source": source if market_source in {"missing", ""} else f"market_price:{market_source} + {source}",
            "estimated": True,
            "note": "费率默认为演示口径，待测试店/财务核对" if status != "missing" else "先补市场价再算这一项",
        }

    commission_item = pct_item("commission", "平台佣金", referral_rate, referral_source, referral_source)
    ad_item = pct_item("ad", "广告预算", ad_rate, "默认 15%", "default")
    return_item = pct_item("return", "退货损耗", return_rate, "默认 8%", "default")

    items = [purchase_item, first_leg_item, fulfill_item, commission_item, ad_item, return_item]
    for item in items:
        item["est"] = bool(item.get("estimated"))

    fixed_cost = None
    if purchase_item["amount"] and first_leg_item["amount"] and fulfill_item["amount"]:
        fixed_cost = Decimal(purchase_item["amount"]) + Decimal(first_leg_item["amount"]) + Decimal(fulfill_item["amount"])

    landed_cost = fixed_cost
    break_even = fixed_cost / (Decimal("1") - variable_rate) if fixed_cost is not None else None
    margin_amount = None
    margin_rate = None
    safety = None
    if fixed_cost is not None and market_price is not None:
        margin_amount = market_price * (Decimal("1") - variable_rate) - fixed_cost
        margin_rate = margin_amount / market_price
        safety = market_price / break_even if break_even and break_even > 0 else None

    summary = {
        "fixed_cost": q(fixed_cost),
        "last_mile": q(fulfill_usd),
        "variable_rate": str(variable_rate.quantize(Decimal("0.0001"))),
        "landed_cost": q(landed_cost),
        "break_even_price": q(break_even),
        "market_price": q(market_price),
        "margin_amount": q(margin_amount),
        "margin_rate": None if margin_rate is None else str(margin_rate.quantize(Decimal("0.0001"))),
        "margin_pct": None if margin_rate is None else str((margin_rate * 100).quantize(Decimal("0.01"))),
        "safety_cushion": None if safety is None else str(safety.quantize(Decimal("0.01"))),
        "chargeable_kg": str(chargeable_kg.quantize(Decimal("0.01"))),
        "actual_kg": str(actual_kg.quantize(Decimal("0.01"))),
        "volumetric_kg": str(volumetric_kg.quantize(Decimal("0.01"))),
        "currency": "USD",
        "referral_rate": str(referral_rate),
        "referral_source": referral_source,
    }

    return {
        "engine_version": ENGINE_VERSION,
        "computable": fixed_cost is not None and market_price is not None,
        "items": items,
        "summary": summary,
        "data_quality": {
            "missing": missing,
            "defaults": defaults,
            "demo_inputs": demo_inputs,
            "is_demo_product": is_demo,
        },
        "fx": str(rates.FX_USD_CNY),
    }
