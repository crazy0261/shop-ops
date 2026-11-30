"""B2 规则内核 R-01~R-11：纯函数，不连库、不 import 框架。

金额一律 Decimal，保留两位；判定值域只有 worth / watch / pass，
不出分的行 verdict 为 None（「没算」与「算出来很差」是两件事）。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

VERDICT_WORTH = "worth"
VERDICT_WATCH = "watch"
VERDICT_PASS = "pass"
VERDICTS = (VERDICT_WORTH, VERDICT_WATCH, VERDICT_PASS)

WEIGHTS = {"margin": Decimal(45), "compete": Decimal(30), "content": Decimal(25)}
MARGIN_SUBWEIGHTS = {"gross_margin": Decimal(50), "safety": Decimal(30), "unit_profit": Decimal(20)}
COMPETE_SUBWEIGHTS = {"supply": Decimal(40), "price_band": Decimal(30), "review_barrier": Decimal(30)}
CONTENT_SUBWEIGHTS = {"visual": Decimal(40), "scene": Decimal(30), "pain": Decimal(30)}

SUPPLIER_WEIGHTS = {
    "rebuy_rate": Decimal(30),
    "rating": Decimal(25),
    "ship_48h": Decimal(15),
    "moq_score": Decimal(15),
    "cross_border": Decimal(15),
}

ADS_RATE = Decimal("0.15")
RETURN_RATE = Decimal("0.08")
HARD_GATE_MIN_MARGIN = Decimal("0.25")
WORTH_THRESHOLD = Decimal(70)
WATCH_THRESHOLD = Decimal(55)
VOLUMETRIC_DIVISOR = Decimal(6000)

MONEY = Decimal("0.01")
ONE_DECIMAL = Decimal("0.1")


def _dec(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    parsed = Decimal(str(value))
    # PostgreSQL numeric 允许 NaN；NaN/Infinity 一律按缺失处理，禁止带进比较。
    if not parsed.is_finite():
        return None
    return parsed


def _missing(value: object) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _bool(value: object) -> bool | None:
    """布尔指标：文本卡里的 "false" / "0" 不能当真。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "y"):
            return True
        if text in ("false", "0", "no", "n"):
            return False
    return None


def _money(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(MONEY, rounding=ROUND_HALF_UP)


def _score(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(ONE_DECIMAL, rounding=ROUND_HALF_UP)


def _clamp01(value: Decimal) -> Decimal:
    return max(Decimal(0), min(Decimal(1), value))


def billable_weight(
    actual_weight: Decimal | float | str | None,
    length: Decimal | float | str | None,
    width: Decimal | float | str | None,
    height: Decimal | float | str | None,
) -> tuple[Decimal | None, str | None]:
    """R-05 计费重：max(实重, 长×宽×高÷6000)；缺任一项返回待补。"""
    actual = _dec(actual_weight)
    dims = [_dec(length), _dec(width), _dec(height)]
    if actual is None or any(item is None for item in dims):
        return None, None
    volumetric = dims[0] * dims[1] * dims[2] / VOLUMETRIC_DIVISOR
    if actual >= volumetric:
        return _money(actual), "实重"
    return _money(volumetric), "体积重"


@dataclass(frozen=True)
class Costs:
    purchase: Decimal | None = None
    first_leg: Decimal | None = None
    last_leg: Decimal | None = None
    commission: Decimal | None = None
    ads: Decimal | None = None
    return_loss: Decimal | None = None
    landed_cost: Decimal | None = None
    variable_rate: Decimal | None = None
    breakeven: Decimal | None = None
    total_cost: Decimal | None = None
    gross_margin: Decimal | None = None
    unit_profit: Decimal | None = None
    safety: Decimal | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {
            key: (None if value is None else str(value))
            for key, value in self.__dict__.items()
        }


def compute_costs(
    *,
    purchase: Decimal | float | str | None,
    first_leg: Decimal | float | str | None,
    last_leg: Decimal | float | str | None,
    market_price: Decimal | float | str | None,
    category_fee_rate: Decimal | float | str | None,
    fx_rate: Decimal | float | str | None,
) -> Costs:
    """R-04/R-06 六项成本与保本价。

    采购与头程以人民币录入，按发生日汇率折美元；尾程直接为美元。
    市场价缺失时佣金 / 广告 / 退货无法计算，但落地成本与保本价仍可算。
    """
    fx = _dec(fx_rate)
    if fx is not None and fx <= 0:
        fx = None
    market = _dec(market_price)
    fee = _dec(category_fee_rate)
    purchase_cny = _dec(purchase)
    first_leg_cny = _dec(first_leg)
    last_leg_value = _dec(last_leg)

    purchase_usd = _money(purchase_cny / fx) if purchase_cny is not None and fx else None
    first_leg_usd = _money(first_leg_cny / fx) if first_leg_cny is not None and fx else None
    last_leg_usd = _money(last_leg_value) if last_leg_value is not None else None

    commission = _money(market * fee) if market is not None and fee is not None else None
    ads = _money(market * ADS_RATE) if market is not None else None
    return_loss = _money(market * RETURN_RATE) if market is not None else None

    landed = None
    if purchase_usd is not None and first_leg_usd is not None and last_leg_usd is not None:
        landed = _money(purchase_usd + first_leg_usd + last_leg_usd)

    variable_rate = fee + ADS_RATE + RETURN_RATE if fee is not None else None
    breakeven = None
    if landed is not None and variable_rate is not None and variable_rate < 1:
        breakeven = _money(landed / (1 - variable_rate))
    elif landed is not None and variable_rate is not None:
        breakeven = Decimal(0)

    total_cost = None
    gross_margin = None
    unit_profit = None
    safety = None
    if market is not None and market > 0:
        if all(item is not None for item in (landed, commission, ads, return_loss)):
            total_cost = _money(landed + commission + ads + return_loss)
            unit_profit = _money(market - total_cost)
            gross_margin = (market - total_cost) / market
        if breakeven is not None and breakeven > 0:
            safety = market / breakeven

    return Costs(
        purchase=purchase_usd,
        first_leg=first_leg_usd,
        last_leg=last_leg_usd,
        commission=commission,
        ads=ads,
        return_loss=return_loss,
        landed_cost=landed,
        variable_rate=None if variable_rate is None else variable_rate.quantize(Decimal("0.0001")),
        breakeven=breakeven,
        total_cost=total_cost,
        # 保留 6 位：硬门槛按真实毛利率比较，避免 24.995% 四舍五入成 25% 后漏判。
        gross_margin=None if gross_margin is None else gross_margin.quantize(Decimal("0.000001")),
        unit_profit=unit_profit,
        safety=None if safety is None else safety.quantize(Decimal("0.0001")),
    )


@dataclass(frozen=True)
class Dimensions:
    margin: Decimal | None = None
    compete: Decimal | None = None
    content: Decimal | None = None
    total: Decimal | None = None
    missing: list[str] = field(default_factory=list)


def _weighted(parts: Mapping[str, tuple[Decimal, Decimal]]) -> Decimal:
    return sum((value * weight for value, weight in parts.values()), Decimal(0))


def score_dimensions(
    *,
    gross_margin: Decimal | float | str | None,
    safety: Decimal | float | str | None,
    unit_profit: Decimal | float | str | None,
    same_sku_supply: Decimal | float | str | None,
    price_band_score: Decimal | float | str | None,
    review_barrier_score: Decimal | float | str | None,
    visual_score: Decimal | float | str | None,
    scene_count: Decimal | float | str | None,
    pain_keyword_count: Decimal | float | str | None,
) -> Dimensions:
    """R-07 三维评分：子项缺失则该维度记「缺数据」，不按 0 分。"""
    missing: list[str] = []

    margin = None
    gm, sf, up = _dec(gross_margin), _dec(safety), _dec(unit_profit)
    if gm is not None and sf is not None and up is not None:
        margin = _score(
            _weighted(
                {
                    "gross_margin": (_clamp01(gm / Decimal("0.60")), MARGIN_SUBWEIGHTS["gross_margin"]),
                    "safety": (_clamp01((sf - 1) / Decimal("0.50")), MARGIN_SUBWEIGHTS["safety"]),
                    "unit_profit": (_clamp01(up / Decimal("5")), MARGIN_SUBWEIGHTS["unit_profit"]),
                }
            )
            * WEIGHTS["margin"]
            / 100
        )
    else:
        missing.append("margin")

    compete = None
    supply, band, barrier = _dec(same_sku_supply), _dec(price_band_score), _dec(review_barrier_score)
    if supply is not None and band is not None and barrier is not None:
        compete = _score(
            _weighted(
                {
                    "supply": (_clamp01(Decimal(1) - supply / Decimal(50)), COMPETE_SUBWEIGHTS["supply"]),
                    "price_band": (_clamp01(band), COMPETE_SUBWEIGHTS["price_band"]),
                    "review_barrier": (_clamp01(barrier), COMPETE_SUBWEIGHTS["review_barrier"]),
                }
            )
            * WEIGHTS["compete"]
            / 100
        )
    else:
        missing.append("compete")

    content = None
    visual, scenes, pains = _dec(visual_score), _dec(scene_count), _dec(pain_keyword_count)
    if visual is not None and scenes is not None and pains is not None:
        content = _score(
            _weighted(
                {
                    "visual": (_clamp01(visual), CONTENT_SUBWEIGHTS["visual"]),
                    "scene": (_clamp01(scenes / Decimal(10)), CONTENT_SUBWEIGHTS["scene"]),
                    "pain": (_clamp01(pains / Decimal(10)), CONTENT_SUBWEIGHTS["pain"]),
                }
            )
            * WEIGHTS["content"]
            / 100
        )
    else:
        missing.append("content")

    present = [value for value in (margin, compete, content) if value is not None]
    total = _score(sum(present, Decimal(0))) if present else None
    return Dimensions(margin=margin, compete=compete, content=content, total=total, missing=missing)


@dataclass(frozen=True)
class PricingDecision:
    verdict: str | None
    total_score: Decimal | None
    margin_score: Decimal | None
    compete_score: Decimal | None
    content_score: Decimal | None
    hard_gate_hit: bool
    capped_reason: str | None
    no_score_reason: str | None
    costs: Costs
    missing: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)

    @property
    def has_score(self) -> bool:
        return self.no_score_reason is None and self.total_score is not None


def decide(
    *,
    purchase: Decimal | float | str | None,
    first_leg: Decimal | float | str | None,
    last_leg: Decimal | float | str | None,
    billable_weight_value: Decimal | float | str | None,
    market_price: Decimal | float | str | None,
    category_fee_rate: Decimal | float | str | None,
    fx_rate: Decimal | float | str | None,
    same_sku_supply: Decimal | float | str | None,
    price_band_score: Decimal | float | str | None,
    review_barrier_score: Decimal | float | str | None,
    visual_score: Decimal | float | str | None,
    scene_count: Decimal | float | str | None,
    pain_keyword_count: Decimal | float | str | None,
    has_demo: bool = False,
    has_estimate: bool = False,
) -> PricingDecision:
    """R-01/R-02/R-03/R-08/R-09：按固定顺序给出结论或不出分原因。"""
    fee = _dec(category_fee_rate)
    costs = compute_costs(
        purchase=purchase,
        first_leg=first_leg,
        last_leg=last_leg,
        market_price=market_price,
        category_fee_rate=category_fee_rate,
        fx_rate=fx_rate,
    )
    missing: list[str] = []

    no_score_reason = None
    fx = _dec(fx_rate)
    if _missing(purchase):
        no_score_reason = "缺采购价，不出分"
    elif _missing(billable_weight_value):
        no_score_reason = "缺计费重，不出分"
    elif fx is None or fx <= 0:
        no_score_reason = "汇率不可用，不出分"
    elif _dec(first_leg) is None or _dec(last_leg) is None:
        # R-04：任一项成本算不出就不出分，不能拿残缺成本卡出部分结论。
        no_score_reason = "缺成本项（头程或尾程），不出分"
    elif fee is None:
        no_score_reason = "缺类目费率，不出分"
    elif fee < 0 or fee >= 1:
        no_score_reason = "费率异常（<0 或 ≥100%），不出分"
    if no_score_reason is not None:
        return PricingDecision(
            verdict=None,
            total_score=None,
            margin_score=None,
            compete_score=None,
            content_score=None,
            hard_gate_hit=False,
            capped_reason=None,
            no_score_reason=no_score_reason,
            costs=costs,
            missing=missing,
            detail={"costs": costs.as_dict()},
        )

    dims = score_dimensions(
        gross_margin=costs.gross_margin,
        safety=costs.safety,
        unit_profit=costs.unit_profit,
        same_sku_supply=same_sku_supply,
        price_band_score=price_band_score,
        review_barrier_score=review_barrier_score,
        visual_score=visual_score,
        scene_count=scene_count,
        pain_keyword_count=pain_keyword_count,
    )
    missing = list(dims.missing)
    if _missing(market_price):
        missing.append("market_price")

    hard_gate_hit = False
    if costs.gross_margin is not None and costs.gross_margin < HARD_GATE_MIN_MARGIN:
        hard_gate_hit = True
    if (
        costs.breakeven is not None
        and costs.gross_margin is not None
        and not _missing(market_price)
        and costs.breakeven > _dec(market_price)
    ):
        hard_gate_hit = True
    if costs.breakeven is not None and costs.breakeven <= 0:
        hard_gate_hit = True

    if dims.total is None:
        # 硬门槛优先于评分：保本价为 0 等情况直接判不做，不等评分维度齐全。
        if hard_gate_hit:
            return PricingDecision(
                verdict=VERDICT_PASS,
                total_score=None,
                margin_score=dims.margin,
                compete_score=dims.compete,
                content_score=dims.content,
                hard_gate_hit=True,
                capped_reason="硬门槛：保本价为 0 或为负",
                no_score_reason=None,
                costs=costs,
                missing=missing,
                detail={"costs": costs.as_dict()},
            )
        return PricingDecision(
            verdict=None,
            total_score=None,
            margin_score=dims.margin,
            compete_score=dims.compete,
            content_score=dims.content,
            hard_gate_hit=False,
            capped_reason=None,
            no_score_reason="缺评分输入，不出分",
            costs=costs,
            missing=missing,
            detail={"costs": costs.as_dict()},
        )

    capped_flags = [flag for flag in missing if flag != "market_price"]
    if has_demo:
        capped_flags.append("demo")
    if has_estimate:
        capped_flags.append("estimate")

    verdict, capped_reason = decide_verdict(
        dims.total,
        hard_gate_hit=hard_gate_hit,
        capped_flags=capped_flags,
        market_missing=_missing(market_price),
    )

    return PricingDecision(
        verdict=verdict,
        total_score=dims.total,
        margin_score=dims.margin,
        compete_score=dims.compete,
        content_score=dims.content,
        hard_gate_hit=hard_gate_hit,
        capped_reason=capped_reason,
        no_score_reason=None,
        costs=costs,
        missing=missing,
        detail={
            "costs": costs.as_dict(),
            "dimensions": {
                "margin": None if dims.margin is None else str(dims.margin),
                "compete": None if dims.compete is None else str(dims.compete),
                "content": None if dims.content is None else str(dims.content),
            },
            "weights": {key: str(value) for key, value in WEIGHTS.items()},
        },
    )


def decide_verdict(
    total: Decimal | float | str,
    *,
    hard_gate_hit: bool = False,
    capped_flags: Sequence[str] = (),
    market_missing: bool = False,
) -> tuple[str, str | None]:
    """R-08/R-09：硬门槛 → 总分区间 → 封顶，顺序不可换。"""
    value = _dec(total)
    assert value is not None
    if hard_gate_hit:
        return VERDICT_PASS, "硬门槛：毛利率低于 25% 或保本价高于市场价"
    if value >= WORTH_THRESHOLD:
        if market_missing:
            return VERDICT_WATCH, "缺市场价，封顶观察"
        if capped_flags:
            return (
                VERDICT_WATCH,
                "存在缺失 / 估算 / 演示数据，封顶观察：" + "、".join(capped_flags),
            )
        return VERDICT_WORTH, None
    if value >= WATCH_THRESHOLD:
        return VERDICT_WATCH, None
    return VERDICT_PASS, None


def supplier_score(
    *,
    rebuy_rate: Decimal | float | str | None,
    rating: Decimal | float | str | None,
    ship_48h: bool | None,
    moq_score: Decimal | float | str | None,
    cross_border: bool | None,
) -> Decimal | None:
    """R-10 供应商独立分：五项齐全才出分，不并入总分。"""
    rebuy = _dec(rebuy_rate)
    rating_value = _dec(rating)
    moq = _dec(moq_score)
    ship = _bool(ship_48h)
    cross = _bool(cross_border)
    if rebuy is None or rating_value is None or moq is None:
        return None
    if ship is None or cross is None:
        return None
    total = (
        _clamp01(rebuy) * SUPPLIER_WEIGHTS["rebuy_rate"]
        + _clamp01(rating_value / Decimal(5)) * SUPPLIER_WEIGHTS["rating"]
        + (Decimal(1) if ship else Decimal(0)) * SUPPLIER_WEIGHTS["ship_48h"]
        + _clamp01(moq) * SUPPLIER_WEIGHTS["moq_score"]
        + (Decimal(1) if cross else Decimal(0)) * SUPPLIER_WEIGHTS["cross_border"]
    )
    return total.quantize(ONE_DECIMAL, rounding=ROUND_HALF_UP)


def input_fingerprint(payload: Mapping) -> str:
    """R-11 输入指纹：规范 JSON 的 SHA-256，同输入同指纹。"""
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def weights_snapshot() -> dict[str, str]:
    return {key: str(value) for key, value in WEIGHTS.items()}


def verdicts_are_three(values: Sequence[str | None]) -> bool:
    """R-03：非空判定只能是三个英文词。"""
    return all(value is None or value in VERDICTS for value in values)
