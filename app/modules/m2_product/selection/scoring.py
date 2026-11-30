"""W5 v2 三维打分：毛利空间 45 / 竞争强度 30 / 内容潜力 25。

- `decision` 只允许 worth / watch / pass；中文只做页面标签；
- 缺采购价：不出分（total=null）、返回 blocked_reason、不猜成本；
- 缺市场价：total=null、最高 watch，不允许 worth；
- 默认/演示数据：结论封顶 watch，不冒充真实调研；
- 供应商五项评分独立在 `supplier`，不并入选品总分。
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from modules.m2_product.selection import cost_model, inputs as sel_inputs, rates, supplier

WEIGHTS = {"margin": 45, "competition": 30, "content": 25}
DECISIONS = ("worth", "watch", "pass")
DECISION_LABELS = {"worth": "值得做", "watch": "观察", "pass": "不做"}


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _val(market: dict, key: str) -> tuple[Decimal | None, str]:
    item = market.get(key) or {}
    value = sel_inputs.dec(item.get("value"))
    return value, (item.get("source") or "missing")


def _sub(key: str, label: str, value, source: str, score: float, formula: str, missing: bool = False) -> dict:
    return {
        "key": key, "label": label,
        "value": None if value is None else str(value),
        "source": source,
        "score": round(clamp(score) * 100, 1),
        "formula": formula,
        "missing": missing,
    }


def score_competition(snapshot: dict, cost: dict, gaps: list[str]) -> dict:
    market = snapshot["market"]
    summary = cost["summary"]

    count, count_src = _val(market, "competitor_count")
    if count is None:
        count = rates.DEFAULT_COMPETITOR_COUNT
        count_src = "default"
        gaps.append("competitor_count（同款链接数）")
    supply = _sub(
        "supply", "同款供给", count, count_src,
        clamp(1 - (float(count) - 3) / 30),
        f"1 -（{count} - 3）/ 30（≤3 个满分，33 个 0 分）",
        missing=count_src == "default",
    )

    low, low_src = _val(market, "price_band_low")
    high, high_src = _val(market, "price_band_high")
    be = sel_inputs.dec(summary.get("break_even_price"))
    if low is None or high is None or high <= low or be is None:
        price_score = 0.5
        price_value = "待补"
        price_src = "default"
        price_formula = "价格带或保本价缺失，按中位 0.5 计（待补）"
        gaps.append("price_band（价格带）")
        price_missing = True
    else:
        price_score = clamp(1 - (float(be) - float(low)) / float(high - low))
        price_value = f"{low}–{high}，保本 {be}"
        price_src = f"{low_src}/{high_src}"
        price_formula = f"1 -（保本价 {be} - 带低 {low}）/（带高 {high} - 带低 {low}）"
        price_missing = False
    price = _sub("price_band", "价格带位置", price_value, price_src, price_score, price_formula, missing=price_missing)

    reviews, reviews_src = _val(market, "median_reviews")
    if reviews is None:
        reviews = Decimal("1500")
        reviews_src = "default"
        gaps.append("median_reviews（头部评价数）")
    barrier = _sub(
        "review_barrier", "评价壁垒", reviews, reviews_src,
        clamp(1 - float(reviews) / 5000),
        f"1 - 头部评价中位数 {reviews} / 5000",
        missing=reviews_src == "default",
    )

    subs = [supply, price, barrier]
    weights = (0.4, 0.3, 0.3)
    dim_score = sum(s["score"] * w for s, w in zip(subs, weights))
    return {
        "key": "competition", "label": "竞争强度", "weight": WEIGHTS["competition"],
        "score": round(dim_score, 1),
        "subs": subs,
        "summary": "同款越少、价格带越宽、头部评价越少，得分越高",
    }


def score_content(snapshot: dict, gaps: list[str]) -> dict:
    market = snapshot["market"]

    visual, visual_src = _val(market, "visual_score")
    if visual is None:
        visual = rates.DEFAULT_VISUAL_SCORE
        visual_src = "default"
        gaps.append("visual_score（可视化程度）")
    visual_sub = _sub(
        "visual", "可视化程度", visual, visual_src, float(visual),
        f"直接取 0–1 输入：{visual}", missing=visual_src == "default",
    )

    scenarios, scen_src = _val(market, "scenario_count")
    if scenarios is None:
        scenarios = rates.DEFAULT_SCENARIO_COUNT
        scen_src = "default"
        gaps.append("scenario_count（可用场景数）")
    scen_sub = _sub(
        "scenarios", "场景数量", scenarios, scen_src, float(scenarios) / 4,
        f"{scenarios} / 4（4 个场景封顶）", missing=scen_src == "default",
    )

    pain, pain_src = _val(market, "pain_hits")
    if pain is None:
        pain = rates.DEFAULT_PAIN_HITS
        pain_src = "default"
        gaps.append("pain_hits（痛点词命中数）")
    pain_sub = _sub(
        "pain", "痛点强度", pain, pain_src, float(pain) / 5,
        f"{pain} / 5（5 个痛点词封顶）", missing=pain_src == "default",
    )

    subs = [visual_sub, scen_sub, pain_sub]
    weights = (0.4, 0.3, 0.3)
    dim_score = sum(s["score"] * w for s, w in zip(subs, weights))
    return {
        "key": "content", "label": "内容潜力", "weight": WEIGHTS["content"],
        "score": round(dim_score, 1),
        "subs": subs,
        "summary": "越能拍出来、场景越多、痛点越具体，内容获客成本越低",
    }


def score_margin(cost: dict, gaps: list[str]) -> dict:
    summary = cost["summary"]
    if not cost["computable"]:
        return {
            "key": "margin", "label": "毛利空间", "weight": WEIGHTS["margin"],
            "score": None, "subs": [], "summary": "采购价/市场价待补，毛利无法计算",
        }
    margin_rate = sel_inputs.dec(summary["margin_rate"]) or Decimal("0")
    margin_amount = sel_inputs.dec(summary["margin_amount"]) or Decimal("0")
    safety = sel_inputs.dec(summary["safety_cushion"]) or Decimal("0")

    rate_sub = _sub(
        "margin_rate", "毛利率", f"{summary['margin_pct']}%", "computed",
        (float(margin_rate) - 0.15) / 0.30,
        f"（毛利率 {summary['margin_pct']}% - 15%）/ 30%（15% 得 0 分，45% 得满分）",
    )
    safety_sub = _sub(
        "safety", "安全垫（市场价÷保本价）", f"{summary['safety_cushion']}×", "computed",
        (float(safety) - 1) / 0.8,
        f"（{summary['safety_cushion']}× - 1）/ 0.8（1 倍 0 分，1.8 倍满分）",
    )
    amount_sub = _sub(
        "margin_amount", "单件毛利额", f"${summary['margin_amount']}", "computed",
        float(margin_amount) / 30,
        f"${summary['margin_amount']} / $30（30 美元封顶）",
    )
    subs = [rate_sub, safety_sub, amount_sub]
    weights = (0.5, 0.3, 0.2)
    dim_score = sum(s["score"] * w for s, w in zip(subs, weights))
    return {
        "key": "margin", "label": "毛利空间", "weight": WEIGHTS["margin"],
        "score": round(dim_score, 1), "subs": subs,
        "summary": "先算保本价，再看市场价留了多少空间",
    }


def inputs_fingerprint(product_id: int, snapshot: dict, referral_rate: str) -> str:
    payload = {
        "engine": cost_model.ENGINE_VERSION,
        "product_id": product_id,
        "cost_cny": snapshot["product"].get("cost_cny"),
        "weight_g": snapshot["product"].get("weight_g"),
        "dims_json": snapshot["product"].get("dims_json"),
        "category_id": snapshot["product"].get("category_id"),
        "market": {k: (v.get("value") if isinstance(v, dict) else v) for k, v in snapshot["market"].items()},
        "weights": WEIGHTS,
        "rates": {
            "fx": str(rates.FX_USD_CNY),
            "ad": str(rates.DEFAULT_AD_RATE),
            "return": str(rates.DEFAULT_RETURN_RATE),
            "referral": referral_rate,
        },
    }
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _blocked_reason(cost: dict, market_missing: bool, cost_missing: bool, capped: bool) -> str:
    if cost_missing and market_missing:
        return "缺采购价 cost_cny 与市场价 market_price：不出分、不猜价；补齐后再决策"
    if cost_missing:
        return "缺采购价 cost_cny：六项成本与保本价算不出来，不出分、不猜价"
    if market_missing:
        return "缺市场价 market_price：佣金/广告/退货与保本对比无法计算，最高只能 watch"
    if capped:
        return "存在默认/演示/待补数据：结论封顶 watch，补齐来源后才能 worth"
    return ""


def evaluate(snapshot: dict) -> dict:
    product = snapshot["product"]
    fields = snapshot["fields"]
    cost = cost_model.build(snapshot)
    # 只有缺失/默认输入才封顶；标准费率档位本身带 est，不阻止 worth。
    gaps: list[str] = list(cost["data_quality"]["missing"])
    supplier_score = supplier.compute(fields, is_demo=bool(snapshot.get("is_demo")))

    market_missing = "market_price（市场价）" in cost["data_quality"]["missing"]
    cost_missing = "cost_cny（采购价）" in cost["data_quality"]["missing"]

    margin = score_margin(cost, gaps)
    competition = score_competition(snapshot, cost, gaps)
    content = score_content(snapshot, gaps)

    dims = [margin, competition, content]
    total = None
    if margin["score"] is not None and not market_missing and not cost_missing:
        total = round(sum(d["score"] * d["weight"] for d in dims) / 100, 1)

    hard_gate = None
    decision = "watch"
    reason = ""

    if cost_missing:
        reason = "缺采购价：不出分，先补 cost_cny；不拿行业均值顶"
    elif market_missing:
        reason = "缺市场价：六项成本不完整，最高只能观察；先补 market_price"
    elif total is None:
        reason = "数据不完整，无法出分；先补齐再决策"
    else:
        summary = cost["summary"]
        margin_rate = float(summary["margin_rate"])
        be = float(summary["break_even_price"])
        market = float(summary["market_price"])
        if margin_rate < 0.25:
            hard_gate = {"code": "E_W5_MARGIN_RED", "message": f"毛利率 {summary['margin_pct']}% 低于 25% 红线"}
            decision = "pass"
            reason = f"毛利率 {summary['margin_pct']}%，扣完佣金/广告/退货后不够覆盖风险，低于 25% 红线"
        elif be > market:
            hard_gate = {"code": "E_W5_BREAK_EVEN", "message": f"保本价 ${summary['break_even_price']} 高于市场价 ${summary['market_price']}"}
            decision = "pass"
            reason = f"保本价 ${summary['break_even_price']} 已经高于市场价 ${summary['market_price']}，卖一单亏一单"
        elif total >= 70:
            decision = "worth"
            reason = (f"毛利率 {summary['margin_pct']}%，保本 ${summary['break_even_price']} / 市场 ${summary['market_price']}，"
                      f"安全垫 {summary['safety_cushion']}×；总分 {total}")
        elif total >= 55:
            decision = "watch"
            reason = f"总分 {total}，介于 55–70：有空间但证据不够硬，先小批量测款"
        else:
            decision = "pass"
            reason = f"总分 {total} 低于 55：毛利/竞争/内容三项里至少两项不达标"

    capped = bool(gaps) and decision == "worth"
    if capped:
        decision = "watch"
        reason += "；但仍有待补/默认数据，按规则封顶「观察」"

    blocked_reason = _blocked_reason(cost, market_missing, cost_missing, capped)
    if hard_gate and not blocked_reason:
        blocked_reason = hard_gate["message"]

    fingerprint = inputs_fingerprint(product["id"], snapshot, cost["summary"]["referral_rate"])

    return {
        "product": {
            "id": product["id"],
            "title": product["title"],
            "category_id": product.get("category_id"),
            "status": product.get("status"),
            "is_test": bool(product.get("is_test")),
            "source_type": product.get("source_type"),
            "source_ref": product.get("source_ref"),
        },
        "weights": WEIGHTS,
        "cost": cost,
        "supplier": supplier_score,
        "dimensions": dims,
        "total": total,
        "decision": decision,
        "decision_label": DECISION_LABELS[decision],
        "conclusion": DECISION_LABELS[decision],
        "reason": reason,
        "blocked_reason": blocked_reason,
        "hard_gate": hard_gate,
        "data_quality": {
            "missing": list(cost["data_quality"]["missing"]),
            "defaults": list(cost["data_quality"]["defaults"]),
            "demo_inputs": list(cost["data_quality"]["demo_inputs"]),
            "is_demo_product": bool(snapshot.get("is_demo")),
            "capped": capped or market_missing or cost_missing,
        },
        "inputs_hash": fingerprint,
        "engine_version": cost_model.ENGINE_VERSION,
        "disclaimer": "演示夹具结果，仅用于流程联调，不构成真实选品决策" if snapshot.get("is_demo") else "",
    }
