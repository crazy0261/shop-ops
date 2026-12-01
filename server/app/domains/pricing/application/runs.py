"""B2 跑批用例：冻结指纹与权重，单事务写批次与全部结论。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

import psycopg

from app.domains.pricing.domain import rules
from app.domains.pricing.infrastructure import repo

DEFAULT_WORKSPACE = uuid.UUID("00000000-0000-0000-0000-000000000001")


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _score01(value: Any) -> str | None:
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except Exception:
        return None
    if not parsed.is_finite():
        return None
    return str(parsed)


def _visual01(value: Any) -> str | None:
    """可视化程度按 0–1 口径；兼容历史按 0–100 录入的值。"""
    parsed = _score01(value)
    if parsed is None:
        return None
    number = Decimal(parsed)
    if number > 1:
        number = number / Decimal(100)
    return str(number)


def _pain_count(value: Any) -> int | None:
    if not isinstance(value, list) or len(value) == 0:
        return None
    return len(value)


def _card_snapshot(card: Mapping | None) -> dict:
    if card is None:
        return {}
    return {
        "purchase": _text(card["purchase"]),
        "first_leg": _text(card["first_leg"]),
        "last_leg": _text(card["last_leg"]),
        "billable_weight": _text(card["billable_weight"]),
        "weight_basis": card["weight_basis"],
    }


def _market_snapshot(market: Mapping | None) -> dict:
    if market is None:
        return {}
    return {
        "market_price": _text(market["market_price"]),
        "category_fee_rate": _text(market["category_fee_rate"]),
        "same_sku_supply": _text(market["same_sku_supply"]),
        "price_band": market["price_band"],
        "review_barrier": market["review_barrier"],
        "visual_score": _text(market["visual_score"]),
        "scene_count": _text(market["scene_count"]),
        "pain_keywords": market["pain_keywords"],
        "source": market["source"],
    }


def _decide(
    card: Mapping | None,
    market: Mapping | None,
    *,
    fx_rate: str,
    has_demo: bool,
    has_estimate: bool,
) -> rules.PricingDecision:
    return rules.decide(
        purchase=card["purchase"] if card else None,
        first_leg=card["first_leg"] if card else None,
        last_leg=card["last_leg"] if card else None,
        billable_weight_value=card["billable_weight"] if card else None,
        market_price=market["market_price"] if market else None,
        category_fee_rate=market["category_fee_rate"] if market else None,
        fx_rate=fx_rate,
        same_sku_supply=market["same_sku_supply"] if market else None,
        price_band_score=_score01(market["price_band"]) if market else None,
        review_barrier_score=_score01(market["review_barrier"]) if market else None,
        visual_score=_visual01(market["visual_score"]) if market else None,
        scene_count=market["scene_count"] if market else None,
        pain_keyword_count=_pain_count(market["pain_keywords"]) if market else None,
        has_demo=has_demo,
        has_estimate=has_estimate,
    )


def generate_run(
    conn: psycopg.Connection,
    *,
    fx_rate: str,
    workspace_id: uuid.UUID = DEFAULT_WORKSPACE,
    store_id: uuid.UUID | None = None,
    has_demo: bool = False,
    has_estimate: bool = False,
) -> dict:
    """生成一轮排名；调用方负责 commit / rollback。"""
    products = repo.list_products(conn, workspace_id)
    snapshots: list[dict] = []
    resolved: list[tuple[Mapping, Mapping | None, Mapping | None]] = []
    for product in products:
        card = repo.get_cost_card(conn, product["id"], store_id)
        market = repo.get_market_input(conn, product["id"])
        snapshots.append(
            {
                "product_id": str(product["id"]),
                "card": _card_snapshot(card),
                "market": _market_snapshot(market),
            }
        )
        resolved.append((product, card, market))

    fingerprint = rules.input_fingerprint(
        {
            "weights": rules.weights_snapshot(),
            "fx_rate": str(fx_rate),
            "store_id": None if store_id is None else str(store_id),
            "has_demo": has_demo,
            "has_estimate": has_estimate,
            "products": snapshots,
        }
    )
    existing = repo.get_run_by_fingerprint(conn, workspace_id, fingerprint)
    if existing is not None:
        return {
            "run_id": str(existing["id"]),
            "fingerprint": fingerprint,
            "reused": True,
            "product_count": existing["product_count"],
            "missing_count": existing["missing_count"],
        }

    results: list[tuple[Mapping, dict]] = []
    for product, card, market in resolved:
        try:
            decision = _decide(
                card, market, fx_rate=fx_rate, has_demo=has_demo, has_estimate=has_estimate
            )
            payload = {
                "margin_score": decision.margin_score,
                "compete_score": decision.compete_score,
                "content_score": decision.content_score,
                "total_score": decision.total_score,
                "verdict": decision.verdict,
                "hard_gate_hit": decision.hard_gate_hit,
                "capped_reason": decision.capped_reason,
                "detail": decision.detail,
            }
        except Exception as exc:  # 单商品失败不炸整批
            payload = {
                "margin_score": None,
                "compete_score": None,
                "content_score": None,
                "total_score": None,
                "verdict": None,
                "hard_gate_hit": False,
                "capped_reason": None,
                "detail": {"error": f"计算失败：{exc}"},
            }
        else:
            detail = dict(payload["detail"])
            detail["missing"] = decision.missing
            if decision.no_score_reason is not None:
                detail["no_score_reason"] = decision.no_score_reason
            if market is not None:
                detail["market_price"] = _text(market["market_price"])
            if card is not None:
                detail["billable_weight"] = _text(card["billable_weight"])
                detail["weight_basis"] = card["weight_basis"]
            payload["detail"] = detail
        results.append((product, payload))

    # 缺数据口径：有缺失维度或被拦截都算；硬门槛 pass 但数据齐全不算缺。
    missing_count = sum(
        1
        for _, payload in results
        if payload["detail"].get("missing")
        or payload["detail"].get("no_score_reason")
        or payload["detail"].get("error")
    )
    run_id = repo.insert_run(
        conn,
        workspace_id=workspace_id,
        fingerprint=fingerprint,
        weights=rules.weights_snapshot(),
        product_count=len(products),
        missing_count=missing_count,
        has_demo=has_demo,
    )
    for product, payload in results:
        repo.insert_decision(
            conn,
            run_id=run_id,
            product_id=product["id"],
            margin_score=payload["margin_score"],
            compete_score=payload["compete_score"],
            content_score=payload["content_score"],
            total_score=payload["total_score"],
            verdict=payload["verdict"],
            hard_gate_hit=payload["hard_gate_hit"],
            capped_reason=payload["capped_reason"],
            detail=payload["detail"],
        )
    return {
        "run_id": str(run_id),
        "fingerprint": fingerprint,
        "reused": False,
        "product_count": len(products),
        "missing_count": missing_count,
    }
