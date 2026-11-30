"""W5 选品评分的费率口径。

原则（2C 禁止项）：
- 不许用"行业平均"冒充真实成本：每个费率都带 source，缺值给"默认区间上限"并显式标 default；
- 页面可看、回执可核；真实费率由主脑/财务替换这里或由类目表提供；
- 金额一律 Decimal，不出现 float 存储。
"""

from __future__ import annotations

from decimal import Decimal

# 1 USD = 7.10 CNY（演示口径；真实按结算汇率）
FX_USD_CNY = Decimal("7.10")
FX_SOURCE = "default"

# 头程人民币/kg：按计费重（max(实重, 体积重)）分档，取默认区间上限
FIRST_LEG_TIERS: tuple[tuple[str | None, Decimal], ...] = (
    ("0.5", Decimal("60")),
    ("2", Decimal("48")),
    ("5", Decimal("40")),
    ("10", Decimal("34")),
    (None, Decimal("30")),
)

# 履约（美金/单）：按计费重分档，取默认区间上限
FULFILLMENT_TIERS: tuple[tuple[str | None, Decimal], ...] = (
    ("0.5", Decimal("3.60")),
    ("1", Decimal("4.20")),
    ("3", Decimal("6.50")),
    ("10", Decimal("9.80")),
    (None, Decimal("15.00")),
)

DEFAULT_AD_RATE = Decimal("0.15")
DEFAULT_RETURN_RATE = Decimal("0.08")
DEFAULT_REFERRAL_RATE = Decimal("0.06")

# 缺重量/尺寸时的默认上限（标 default，结论最多"观察"）
DEFAULT_WEIGHT_G = Decimal("1000")
DEFAULT_DIMS_CM = {"l": Decimal("30"), "w": Decimal("20"), "h": Decimal("15")}

VOLUMETRIC_DIVISOR = Decimal("6000")  # cm³ / 6000 = kg（空运惯例）
DEFAULT_COMPETITOR_COUNT = Decimal("15")
DEFAULT_PRICE_BAND_LOW = Decimal("0")
DEFAULT_PRICE_BAND_HIGH = Decimal("0")
DEFAULT_VISUAL_SCORE = Decimal("0.5")
DEFAULT_SCENARIO_COUNT = Decimal("2")
DEFAULT_PAIN_HITS = Decimal("1")

MONEY = Decimal("0.01")


def tier_rate(kg: Decimal, tiers: tuple[tuple[str | None, Decimal], ...]) -> Decimal:
    for limit, rate in tiers:
        if limit is None or kg <= Decimal(limit):
            return rate
    return tiers[-1][1]


def first_leg_rmb_per_kg(chargeable_kg: Decimal) -> Decimal:
    return tier_rate(chargeable_kg, FIRST_LEG_TIERS)


def fulfillment_usd(chargeable_kg: Decimal) -> Decimal:
    return tier_rate(chargeable_kg, FULFILLMENT_TIERS)


def describe() -> list[dict]:
    """给 UI 的口径清单：每一项都能被人工核对。"""
    tiers_in = " / ".join([f"≤{k}kg:¥{v}" for k, v in FIRST_LEG_TIERS if k])
    tiers_us = " / ".join([f"≤{k}kg:${v}" for k, v in FULFILLMENT_TIERS if k])
    return [
        {"key": "fx", "label": "汇率 USD/CNY", "value": str(FX_USD_CNY), "unit": "CNY/USD", "source": FX_SOURCE,
         "note": "演示口径；真实按结算到账汇率替换"},
        {"key": "first_leg", "label": "头程（空运，按计费重）", "value": tiers_in + f" / >10kg:¥{FIRST_LEG_TIERS[-1][1]}", "unit": "CNY/kg", "source": "default",
         "note": "取默认区间上限；有物流报价后替换"},
        {"key": "fulfillment", "label": "履约（拣货+尾程）", "value": tiers_us + f" / >10kg:${FULFILLMENT_TIERS[-1][1]}", "unit": "USD/单", "source": "default",
         "note": "按计费重分档，取默认区间上限"},
        {"key": "referral", "label": "平台佣金", "value": "类目表 rate（默认 6%）", "unit": "%售价", "source": "category_map",
         "note": "见 category_map.json；真实费率待测试店核对"},
        {"key": "ad", "label": "广告预算", "value": str(DEFAULT_AD_RATE), "unit": "%售价", "source": "default",
         "note": "默认 15%，可按账号实际投放替换"},
        {"key": "return", "label": "退货损耗", "value": str(DEFAULT_RETURN_RATE), "unit": "%售价", "source": "default",
         "note": "默认 8%，含退货货损与二次销售折价"},
        {"key": "volumetric", "label": "体积重除数", "value": str(VOLUMETRIC_DIVISOR), "unit": "cm³/kg", "source": "default",
         "note": "长×宽×高(cm) ÷ 6000；与实际货代口径不同时替换"},
    ]
