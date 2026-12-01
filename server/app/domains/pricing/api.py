"""B2 选品定价：8 条接口（D2 §7.2）。"""

from __future__ import annotations

import os
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.pricing.application import runs as run_service
from app.domains.pricing.domain import rules
from app.domains.pricing.infrastructure import repo

router = APIRouter(prefix="/api/v1/pricing", tags=["pricing"])

FX_ENV = "APP_FX_USD_CNY"


def _uuid(value: str, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AppError(400, "request.invalid", f"{field} 不合法") from exc


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise AppError(400, "request.invalid", "金额必须是定点小数") from exc
    if not parsed.is_finite():
        raise AppError(400, "request.invalid", "金额必须是定点小数")
    return parsed


def _money(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _fx_rate() -> str:
    raw = os.environ.get(FX_ENV, "").strip()
    if raw:
        try:
            rate = Decimal(raw)
        except InvalidOperation:
            rate = Decimal(0)
        if rate.is_finite() and rate > 0:
            return str(rate)
    raise AppError(503, "dependency.unavailable", "汇率不可用，请等待资金域提供发生日汇率")


class CostCardIn(BaseModel):
    purchase: Decimal | None = None
    first_leg: Decimal | None = None
    last_leg: Decimal | None = None
    commission: Decimal | None = None
    ads: Decimal | None = None
    return_loss: Decimal | None = None
    billable_weight: Decimal | None = None
    weight_basis: str | None = None


class MarketInputIn(BaseModel):
    market_price: Decimal | None = None
    category_fee_rate: Decimal | None = None
    same_sku_supply: int | None = None
    price_band: str | None = None
    review_barrier: str | None = None
    visual_score: Decimal | None = None
    scene_count: int | None = None
    pain_keywords: list[str] = Field(default_factory=list)
    source: dict = Field(default_factory=dict)


class RunIn(BaseModel):
    store_id: str | None = None
    has_demo: bool = False
    has_estimate: bool = False


def _ensure_product(conn: psycopg.Connection, product_id: uuid.UUID) -> None:
    if not repo.product_exists(conn, product_id):
        raise AppError(404, "not_found", "商品不存在")


def _card_payload(card, requested_store: uuid.UUID | None) -> dict:
    if card is None:
        return {"costs": None, "message": "未录入成本卡"}
    return {
        "id": str(card["id"]),
        "store_id": None if card["store_id"] is None else str(card["store_id"]),
        "applied_store": card["store_id"] is not None,
        "requested_store": None if requested_store is None else str(requested_store),
        "purchase": _money(card["purchase"]),
        "first_leg": _money(card["first_leg"]),
        "last_leg": _money(card["last_leg"]),
        "commission": _money(card["commission"]),
        "ads": _money(card["ads"]),
        "return_loss": _money(card["return_loss"]),
        "billable_weight": _money(card["billable_weight"]),
        "landed_cost": _money(card["landed_cost"]),
        "breakeven": _money(card["breakeven"]),
        "weight_basis": card["weight_basis"],
    }


@router.get("/costs/{product_id}")
def get_costs(
    product_id: str,
    store_id: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target = _uuid(product_id, "product_id")
    _ensure_product(conn, target)
    store = _uuid(store_id, "store_id") if store_id else None
    card = repo.get_cost_card(conn, target, store)
    if store is not None and card is not None and card["store_id"] is None:
        payload = _card_payload(card, store)
        payload["applied_store"] = False
        return payload
    return _card_payload(card, store)


@router.put("/costs/{product_id}")
def put_costs(
    product_id: str,
    body: CostCardIn,
    store_id: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target = _uuid(product_id, "product_id")
    _ensure_product(conn, target)
    store = _uuid(store_id, "store_id") if store_id else None
    values = body.model_dump()
    market = repo.get_market_input(conn, target)
    fee = market["category_fee_rate"] if market else None
    fx = os.environ.get(FX_ENV, "").strip() or None
    costs = rules.compute_costs(
        purchase=values["purchase"],
        first_leg=values["first_leg"],
        last_leg=values["last_leg"],
        market_price=market["market_price"] if market else None,
        category_fee_rate=fee,
        fx_rate=fx if fx else "0",
    )
    breakeven = costs.breakeven if fx else None
    repo.upsert_cost_card(
        conn, product_id=target, store_id=store, values=values, breakeven=breakeven
    )
    conn.commit()
    return _card_payload(repo.get_cost_card(conn, target, store), store)


@router.get("/market-inputs/{product_id}")
def get_market_input(
    product_id: str, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(product_id, "product_id")
    _ensure_product(conn, target)
    row = repo.get_market_input(conn, target)
    if row is None:
        return {"market_input": None, "message": "未录入市场数据"}
    return {
        "market_input": {
            "market_price": _money(row["market_price"]),
            "category_fee_rate": _money(row["category_fee_rate"]),
            "same_sku_supply": row["same_sku_supply"],
            "price_band": row["price_band"],
            "review_barrier": row["review_barrier"],
            "visual_score": _money(row["visual_score"]),
            "scene_count": row["scene_count"],
            "pain_keywords": row["pain_keywords"],
            "source": row["source"],
        }
    }


@router.put("/market-inputs/{product_id}")
def put_market_input(
    product_id: str,
    body: MarketInputIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target = _uuid(product_id, "product_id")
    _ensure_product(conn, target)
    repo.upsert_market_input(conn, product_id=target, values=body.model_dump())
    conn.commit()
    return get_market_input(product_id, conn)


@router.post("/runs")
def create_run(body: RunIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    fx = _fx_rate()
    store = _uuid(body.store_id, "store_id") if body.store_id else None
    result = run_service.generate_run(
        conn,
        fx_rate=fx,
        store_id=store,
        has_demo=body.has_demo,
        has_estimate=body.has_estimate,
    )
    conn.commit()
    return result


@router.get("/runs/{run_id}")
def get_run(
    run_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50),
    verdict: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if page_size not in (50, 100, 200):
        raise AppError(400, "request.invalid", "每页条数只能是 50 / 100 / 200")
    target = _uuid(run_id, "run_id")
    run = repo.get_run(conn, target)
    if run is None:
        raise AppError(404, "not_found", "批次不存在")
    decisions = repo.list_decisions(conn, target)
    if verdict is not None:
        decisions = [row for row in decisions if row["verdict"] == verdict]
    start = (page - 1) * page_size
    items = decisions[start : start + page_size]
    return {
        "run": {
            "id": str(run["id"]),
            "fingerprint": run["fingerprint"],
            "weights": run["weights"],
            "product_count": run["product_count"],
            "missing_count": run["missing_count"],
            "has_demo": run["has_demo"],
            "created_at": run["created_at"].isoformat(),
        },
        "items": [
            {
                "product_id": str(row["product_id"]),
                "product_title": row.get("product_title"),
                "margin_score": _money(row["margin_score"]),
                "compete_score": _money(row["compete_score"]),
                "content_score": _money(row["content_score"]),
                "total_score": _money(row["total_score"]),
                "verdict": row["verdict"],
                "hard_gate_hit": row["hard_gate_hit"],
                "capped_reason": row["capped_reason"],
                "detail": row["detail"],
            }
            for row in items
        ],
        "total": len(decisions),
        "page": page,
        "page_size": page_size,
    }


@router.get("/decisions/{product_id}")
def get_decision(
    product_id: str, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(product_id, "product_id")
    _ensure_product(conn, target)
    row = repo.latest_decision(conn, target)
    if row is None:
        raise AppError(404, "not_found", "尚无定价结论")
    return {
        "product_id": str(row["product_id"]),
        "run_id": str(row["run_id"]),
        "fingerprint": row["fingerprint"],
        "weights": row["weights"],
        "margin_score": _money(row["margin_score"]),
        "compete_score": _money(row["compete_score"]),
        "content_score": _money(row["content_score"]),
        "total_score": _money(row["total_score"]),
        "verdict": row["verdict"],
        "hard_gate_hit": row["hard_gate_hit"],
        "capped_reason": row["capped_reason"],
        "detail": row["detail"],
    }


@router.get("/rates")
def get_rates() -> dict:
    fx = _fx_rate()
    return {"base": "USD", "quote": "CNY", "rate": fx, "source": "env"}
