"""G2 演示种子：20 条 is_test=1 演示商品（只写 g2demo 工作区，不碰真实货盘）。

用途：G1 商品档案未交付期间，让 W5/W6 全链路能跑、能复算、能导出。
红线：
- 全部 is_test=1；source_ref 带 DEMO-SEED-G2 前缀，可一键识别/清理；
- 页面与回执显式标注"演示夹具，非真实调研"；成本缺值留空（待补），不编造"行业平均"；
- 图片是纯色占位 PNG，license_note 写明"无商品内容"。

用法：
  PYTHONPATH=app .venv/bin/python -m modules.m2_product.selection.demo_seed
  PYTHONPATH=app .venv/bin/python -m modules.m2_product.selection.demo_seed --reset
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[3]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from config import settings  # noqa: E402
from core import db, events, workspace  # noqa: E402
from modules.m2_product.selection import store  # noqa: E402
from modules.m3_listing import store as listing_store  # noqa: E402

DEMO_WORKSPACE = "g2demo"
SOURCE_REF_PREFIX = "DEMO-SEED-G2:"

# 20 条夹具：只用演示数值；cost_cny=None 表示采购价待补（绝不用行业均值顶）。
FIXTURES: list[dict] = [
    {
        "key": "ottoman", "title_zh": "折叠收纳凳", "title_en": "Folding Storage Ottoman with Linen-Look Fabric",
        "category": "home_furniture", "cost_cny": "68.00", "weight_g": 2600, "dims_cm": {"l": 45, "w": 35, "h": 30},
        "material": "linen-look fabric", "color": "beige", "dims_text": "17.7 x 13.8 x 11.8 in",
        "weight_text": "5.7 lb", "features": ["Folds flat when not in use", "Lid doubles as a footrest", "Stitched seams with a firm frame"],
        "scenarios": ["entryway seating", "bedroom blanket storage"], "package": "1 ottoman, 1 assembly sheet",
        "market": {"market_price": "39.99", "competitor_count": "18", "price_band_low": "29.99", "price_band_high": "49.99",
                    "median_reviews": "1200", "visual_score": "0.8", "scenario_count": "3", "pain_hits": "2"},
        "note": "大件泡货：体积重 7.88kg，空运头程把毛利吃穿 → 不做",
    },
    {
        "key": "wheel-brush", "title_zh": "轮毂清洁刷", "title_en": "Wheel Rim Cleaning Brush with Soft Bristles",
        "category": "car_accessories", "cost_cny": "5.80", "weight_g": 120, "dims_cm": {"l": 25, "w": 8, "h": 6},
        "material": "PP handle with microfiber bristles", "color": "black", "dims_text": "9.8 x 3.1 x 2.4 in",
        "weight_text": "4.2 oz", "features": ["Bristle head reaches rim gaps", "Non-slip handle grip", "Rinses clean under a tap"],
        "scenarios": ["weekly wheel cleaning", "garage detailing"], "package": "1 brush",
        "market": {"market_price": "17.99", "competitor_count": "35", "price_band_low": "9.99", "price_band_high": "19.99",
                    "median_reviews": "3000", "visual_score": "0.6", "scenario_count": "2", "pain_hits": "3"},
        "note": "同款 35 个、头部 3000 评价，内容 57 分 → 观察",
    },
    {
        "key": "wash-mitt", "title_zh": "洗车手套", "title_en": "Microfiber Car Wash Mitt with Elastic Cuff",
        "category": "car_accessories", "cost_cny": "9.50", "weight_g": 90, "dims_cm": {"l": 20, "w": 15, "h": 5},
        "material": "microfiber", "color": "gray", "dims_text": "7.9 x 5.9 x 2.0 in", "weight_text": "3.2 oz",
        "features": ["Elastic cuff keeps the mitt in place", "Two-sided pile for washing and drying", "Machine washable"],
        "scenarios": ["car washing", "glass wiping"], "package": "1 wash mitt",
        "market": {"market_price": "12.99", "competitor_count": "12", "price_band_low": "8.99", "price_band_high": "16.99",
                    "median_reviews": "900", "visual_score": "0.7", "scenario_count": "2", "pain_hits": "2"},
        "note": "毛利率 14.7% 低于 25% 红线 → 不做",
    },
    {
        "key": "pet-brush", "title_zh": "宠物除毛刷", "title_en": "Pet Grooming Brush with Self-Cleaning Comb",
        "category": "pet_supplies", "cost_cny": "5.80", "weight_g": 150, "dims_cm": {"l": 18, "w": 10, "h": 4},
        "material": "ABS frame with metal comb", "color": "mint green", "dims_text": "7.1 x 3.9 x 1.6 in",
        "weight_text": "5.3 oz", "features": ["One-press comb release", "Rounded teeth protect skin", "Grip handle for long sessions"],
        "scenarios": ["daily coat care", "seasonal shedding"], "package": "1 grooming brush",
        "market": {"market_price": "15.99", "competitor_count": "22", "price_band_low": "9.99", "price_band_high": "24.99",
                    "median_reviews": "800", "visual_score": "0.7", "scenario_count": "3", "pain_hits": "4"},
        "note": "轻小件 + 痛点明确 → 值得做（演示）",
    },
    {
        "key": "storage-box", "title_zh": "折叠收纳箱", "title_en": "Collapsible Storage Bin with Lid",
        "category": "storage", "cost_cny": "22.00", "weight_g": 900, "dims_cm": {"l": 35, "w": 25, "h": 20},
        "material": "PP board with fabric wrap", "color": "cream", "dims_text": "13.8 x 9.8 x 7.9 in",
        "weight_text": "2.0 lb", "features": ["Collapses to a flat profile", "Lid keeps dust out", "Handles on both sides"],
        "scenarios": ["closet shelves", "car trunk"], "package": "1 storage bin, 1 lid",
        "market": {"market_price": "24.99", "competitor_count": "9", "price_band_low": "19.99", "price_band_high": "34.99",
                    "median_reviews": "600", "visual_score": "0.5", "scenario_count": "3", "pain_hits": "1"},
        "note": "保本价 $53.2 高于市场价 $24.99 → 不做",
    },
    {
        "key": "garlic-press", "title_zh": "手动绞蒜器", "title_en": "Manual Garlic Chopper with Pull Cord",
        "category": "kitchen", "cost_cny": "7.50", "weight_g": 220, "dims_cm": {"l": 12, "w": 8, "h": 8},
        "material": "ABS body with stainless steel blades", "color": "white", "dims_text": "4.7 x 3.1 x 3.1 in",
        "weight_text": "7.8 oz", "features": ["Pull cord spins the blades", "Bowl separates for rinsing", "No countertop space needed"],
        "scenarios": ["garlic prep", "herb chopping"], "package": "1 chopper, 1 blade set",
        "market": {"market_price": "16.99", "competitor_count": "8", "price_band_low": "12.99", "price_band_high": "22.99",
                    "median_reviews": "700", "visual_score": "0.75", "scenario_count": "3", "pain_hits": "3"},
        "note": "同款少、可视化强 → 值得做（演示）",
    },
    {
        "key": "fridge-bin", "title_zh": "冰箱收纳盒", "title_en": "Fridge Storage Bin with Clear Front Panel",
        "category": "kitchen", "cost_cny": "8.00", "weight_g": 380, "dims_cm": {"l": 30, "w": 20, "h": 12},
        "material": "PET body with PP lid", "color": "clear", "dims_text": "11.8 x 7.9 x 4.7 in",
        "weight_text": "13.4 oz", "features": ["Stackable footprint", "Clear panel shows contents", "Pull-out handle"],
        "scenarios": ["fridge shelves", "pantry drawers"], "package": "1 storage bin",
        "market": {"market_price": "34.99", "competitor_count": "12", "price_band_low": "24.99", "price_band_high": "44.99",
                    "median_reviews": "1000", "visual_score": "0.55", "scenario_count": "2", "pain_hits": "2"},
        "note": "毛利 26% 刚过线，总分 57.6 → 观察",
    },
    {
        "key": "cat-scratcher", "title_zh": "猫抓板", "title_en": "Cat Scratcher Board with Catnip Bag",
        "category": "pet_supplies", "cost_cny": "8.90", "weight_g": 450, "dims_cm": {"l": 40, "w": 20, "h": 5},
        "material": "corrugated cardboard", "color": "natural", "dims_text": "15.7 x 7.9 x 2.0 in",
        "weight_text": "15.9 oz", "features": ["Reversible board doubles service life", "Catnip bag included", "Low profile fits under a chair"],
        "scenarios": ["indoor scratching", "play corner"], "package": "1 scratcher, 1 catnip bag",
        "market": {"market_price": "24.99", "competitor_count": "20", "price_band_low": "15.99", "price_band_high": "29.99",
                    "median_reviews": "1000", "visual_score": "0.5", "scenario_count": "3", "pain_hits": "4"},
        "note": "内容潜力高但竞争中等 → 观察",
    },
    {
        "key": "underbed-bag", "title_zh": "床底收纳袋", "title_en": "Under-Bed Storage Bag with Zipper Top",
        "category": "storage", "cost_cny": None, "weight_g": 500, "dims_cm": {"l": 60, "w": 40, "h": 10},
        "material": "non-woven fabric", "color": "gray", "dims_text": "23.6 x 15.7 x 3.9 in",
        "weight_text": "17.6 oz", "features": ["Flat profile fits under a bed", "Zipper top with handle", "Clear label slot"],
        "scenarios": ["seasonal bedding storage", "dorm room moving"], "package": "1 storage bag",
        "market": {"market_price": "39.99", "competitor_count": "14", "price_band_low": "29.99", "price_band_high": "49.99",
                    "median_reviews": "500", "visual_score": "0.45", "scenario_count": "2", "pain_hits": "2"},
        "note": "采购价待补：不猜成本，结论封顶观察",
    },
    {
        "key": "picnic-mat", "title_zh": "便携野餐垫", "title_en": "Portable Picnic Mat with Waterproof Backing",
        "category": "outdoor", "cost_cny": "26.00", "weight_g": 800, "dims_cm": {"l": 50, "w": 40, "h": 8},
        "material": "polyester surface with PE backing", "color": "khaki", "dims_text": "59.1 x 78.7 in (open)",
        "weight_text": "1.8 lb", "features": ["Folds into a carry strap", "Waterproof backing", "Wipe-clean surface"],
        "scenarios": ["park picnic", "beach trip"], "package": "1 picnic mat",
        "market": {"market_price": "55.99", "competitor_count": "10", "price_band_low": "39.99", "price_band_high": "69.99",
                    "median_reviews": "900", "visual_score": "0.6", "scenario_count": "2", "pain_hits": "2"},
        "note": "毛利率 26% 但内容分 51 → 观察",
    },
    {
        "key": "camp-table", "title_zh": "折叠露营桌", "title_en": "Folding Camping Table with Aluminum Top",
        "category": "outdoor", "cost_cny": "120.00", "weight_g": 3000, "dims_cm": {"l": 60, "w": 45, "h": 15},
        "material": "aluminum frame", "color": "silver", "dims_text": "23.6 x 17.7 x 5.9 in (folded)",
        "weight_text": "6.6 lb", "features": ["Folds into a carry bag", "One-piece aluminum top", "Locking legs"],
        "scenarios": ["camp cooking", "tailgate setup"], "package": "1 table, 1 carry bag",
        "market": {"market_price": "89.99", "competitor_count": "6", "price_band_low": "69.99", "price_band_high": "119.99",
                    "median_reviews": "400", "visual_score": "0.7", "scenario_count": "3", "pain_hits": "1"},
        "note": "大件：计费重 6.75kg，头程 $32 → 不做",
    },
    {
        "key": "side-table", "title_zh": "沙发边桌", "title_en": "C-Shaped Sofa Side Table with Metal Frame",
        "category": "home_furniture", "cost_cny": "260.00", "weight_g": 5200, "dims_cm": {"l": 55, "w": 40, "h": 20},
        "material": "MDF top with steel frame", "color": "walnut", "dims_text": "21.7 x 15.7 x 7.9 in (packed)",
        "weight_text": "11.5 lb", "features": ["C-shape slides over a sofa arm", "Steel frame with powder coating", "Flat-packed carton"],
        "scenarios": ["living room side table", "bedside tray"], "package": "1 table, 1 hardware bag",
        "market": {"market_price": "129.99", "competitor_count": "11", "price_band_low": "99.99", "price_band_high": "169.99",
                    "median_reviews": "300", "visual_score": "0.65", "scenario_count": "2", "pain_hits": "1"},
        "note": "大件家具：毛利 8% → 不做",
    },
    {
        "key": "folding-bucket", "title_zh": "折叠水桶", "title_en": "Collapsible Water Bucket for Camping",
        "category": "outdoor", "cost_cny": "18.00", "weight_g": 300, "dims_cm": {"l": 30, "w": 30, "h": 10},
        "material": "TPE body with PP rim", "color": "blue", "dims_text": "11.8 x 11.8 x 3.9 in (collapsed)",
        "weight_text": "10.6 oz", "features": ["Collapses to a flat disc", "Carry handle on the rim", "Holds water for camp cleanup"],
        "scenarios": ["camp washing", "car cleaning"], "package": "1 folding bucket",
        "market": {"market_price": "24.99", "competitor_count": "16", "price_band_low": "17.99", "price_band_high": "32.99",
                    "median_reviews": "1100", "visual_score": "0.55", "scenario_count": "2", "pain_hits": "2"},
        "note": "保本价 $27.0 高于市场价 → 不做",
    },
    {
        "key": "drain-basket", "title_zh": "沥水篮", "title_en": "Kitchen Drain Basket with Removable Colander",
        "category": "kitchen", "cost_cny": "9.00", "weight_g": 280, "dims_cm": {"l": 35, "w": 25, "h": 12},
        "material": "PP", "color": "white", "dims_text": "13.8 x 9.8 x 4.7 in",
        "weight_text": "9.9 oz", "features": ["Removable colander insert", "Drip tray underneath", "Stackable with bowls"],
        "scenarios": ["vegetable washing", "sink organization"], "package": "1 basket, 1 colander",
        "market": {"market_price": "19.99", "competitor_count": "13", "price_band_low": "14.99", "price_band_high": "27.99",
                    "median_reviews": "800", "visual_score": "0.5", "scenario_count": "2", "pain_hits": "1"},
        "note": "保本价 $27.6 高于市场价 → 不做",
    },
    {
        "key": "kitchen-rack", "title_zh": "硅胶厨房收纳架", "title_en": "Silicone Kitchen Utensil Rest with Drip Tray",
        "category": "kitchen", "cost_cny": "11.00", "weight_g": 320, "dims_cm": {"l": 25, "w": 15, "h": 6},
        "material": "food-contact silicone", "color": "terracotta", "dims_text": "9.8 x 5.9 x 2.4 in",
        "weight_text": "11.3 oz", "features": ["Raised ridges keep utensils apart", "Drip tray pulls out", "Sits flat on a counter"],
        "scenarios": ["stove-side resting", "spoon rest"], "package": "1 rest, 1 drip tray",
        "market": {"market_price": "21.99", "competitor_count": "10", "price_band_low": "12.99", "price_band_high": "29.99",
                    "median_reviews": "500", "visual_score": "0.7", "scenario_count": "3", "pain_hits": "3"},
        "note": "轻小件、内容强 → 值得做（演示）",
    },
    {
        "key": "drawer-divider", "title_zh": "抽屉分隔盒", "title_en": "Drawer Divider Set with Adjustable Compartments",
        "category": "storage", "cost_cny": "6.00", "weight_g": 200, "dims_cm": {"l": 30, "w": 20, "h": 5},
        "material": "PP", "color": "white", "dims_text": "11.8 x 7.9 x 2.0 in",
        "weight_text": "7.1 oz", "features": ["Adjustable dividers", "Fits standard drawers", "Stackable trays"],
        "scenarios": ["cutlery drawer", "desk organization"], "package": "1 divider set",
        "market": {"market_price": "18.99", "competitor_count": "14", "price_band_low": "11.99", "price_band_high": "24.99",
                    "median_reviews": "400", "visual_score": "0.55", "scenario_count": "2", "pain_hits": "2"},
        "note": "总分 57.5 → 观察",
    },
    {
        "key": "feeding-mat", "title_zh": "宠物喂食垫", "title_en": "Pet Feeding Mat with Raised Edge",
        "category": "pet_supplies", "cost_cny": "12.00", "weight_g": 400, "dims_cm": {"l": 45, "w": 30, "h": 3},
        "material": "silicone", "color": "gray", "dims_text": "17.7 x 11.8 x 1.2 in",
        "weight_text": "14.1 oz", "features": ["Raised edge catches spills", "Wipes clean", "Non-slip backing"],
        "scenarios": ["daily feeding", "water bowl station"], "package": "1 feeding mat",
        "market": {"market_price": "24.99", "competitor_count": "7", "price_band_low": "15.99", "price_band_high": "29.99",
                    "median_reviews": "600", "visual_score": "0.65", "scenario_count": "2", "pain_hits": "2"},
        "note": "总分 65.3 → 观察",
    },
    {
        "key": "car-bin", "title_zh": "车载垃圾桶", "title_en": "Car Trash Bin with Lid and Liner",
        "category": "car_accessories", "cost_cny": "10.00", "weight_g": 350, "dims_cm": {"l": 20, "w": 12, "h": 12},
        "material": "ABS with PU lid", "color": "black", "dims_text": "7.9 x 4.7 x 4.7 in",
        "weight_text": "12.3 oz", "features": ["Lid keeps the cabin tidy", "Liner bag clips inside", "Hangs on a seat back"],
        "scenarios": ["daily commute", "road trips"], "package": "1 trash bin, 1 liner pack",
        "market": {"market_price": "19.99", "competitor_count": "16", "price_band_low": "12.99", "price_band_high": "24.99",
                    "median_reviews": None, "visual_score": "0.7", "scenario_count": "3", "pain_hits": "3"},
        "note": "头部评价待补：默认 1500，结论封顶观察",
    },
    {
        "key": "gap-filler", "title_zh": "车载缝隙收纳", "title_en": "Car Seat Gap Filler with Storage Pocket",
        "category": "car_accessories", "cost_cny": "13.00", "weight_g": 600, "dims_cm": {"l": 35, "w": 15, "h": 8},
        "material": "PU leather with ABS frame", "color": "black", "dims_text": "13.8 x 5.9 x 3.1 in",
        "weight_text": "1.3 lb", "features": ["Fills the seat-console gap", "Pocket holds a phone and coins", "Fits most sedans"],
        "scenarios": ["commute storage", "rideshare cleanup"], "package": "1 gap filler",
        "market": {"market_price": "29.99", "competitor_count": "9", "price_band_low": "19.99", "price_band_high": "34.99",
                    "median_reviews": "1300", "visual_score": "0.6", "scenario_count": "3", "pain_hits": "3"},
        "note": "总分 71.5 → 值得做（演示）",
    },
    {
        "key": "laundry-bag", "title_zh": "加厚洗衣袋", "title_en": "Heavy-Duty Laundry Bag with Zipper",
        "category": "storage", "cost_cny": None, "weight_g": 180, "dims_cm": {"l": 40, "w": 30, "h": 2},
        "material": "polyester mesh", "color": "white", "dims_text": "23.6 x 17.7 in",
        "weight_text": "6.3 oz", "features": ["Zipper closure with a pull tab", "Mesh lets water through", "Hangs on a hook"],
        "scenarios": ["dorm laundry", "travel sorting"], "package": "1 laundry bag",
        "market": {"market_price": "18.99", "competitor_count": "25", "price_band_low": "13.99", "price_band_high": "27.99",
                    "median_reviews": "500", "visual_score": None, "scenario_count": "2", "pain_hits": "2"},
        "note": "采购价与可视化程度待补：不猜，结论封顶观察",
    },
]


# ---------------------------------------------------------------- 占位图（纯 Python，无第三方依赖）

def _row_bytes(width: int, left: bytes, middle: bytes, right: bytes | None = None) -> bytes:
    return left + middle * width + (right or b"")


def write_placeholder_png(path: Path, size: int, accent: bytes, base: bytes, ink: bytes, block: int) -> None:
    """1000×1000 纯色占位图：暖白底 + 琥珀细边 + 深墨蓝方块（无文字、无商品内容）。"""
    border = 6
    block = max(60, min(block, size // 2))
    x0 = (size - block) // 2
    x1 = x0 + block

    def row_at(y: int) -> bytes:
        if y < border or y >= size - border:
            return accent * size
        if x0 <= y < x1:
            return accent * border + base * (x0 - border) + ink * block + base * (size - x1 - border) + accent * border
        return accent * border + base * (size - 2 * border) + accent * border

    raw = b"".join(b"\x00" + row_at(y) for y in range(size))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


# ---------------------------------------------------------------- 种子

def _fields_of(fixture: dict) -> dict[str, str]:
    fields = {
        "title_en": fixture["title_en"],
        "material": fixture["material"],
        "color": fixture["color"],
        "dimensions": fixture["dims_text"],
        "weight": fixture["weight_text"],
        "package_includes": fixture["package"],
        "demo_note": "演示夹具：数值仅用于 G2 流程联调，非真实调研",
    }
    for index, feature in enumerate(fixture["features"], start=1):
        fields[f"feature_{index}"] = feature
    for index, scenario in enumerate(fixture["scenarios"], start=1):
        fields[f"scenario_{index}"] = scenario

    # 供应商五项 + 上架必填的本地 SKU/库存；全部明确标 demo，不冒充真实调研。
    seed = sum(ord(c) for c in fixture["key"])
    fields.update({
        "supplier_repeat_rate": f"{0.28 + (seed % 20) / 100:.2f}",
        "supplier_rating": f"{4.2 + (seed % 8) / 10:.1f}",
        "supplier_ship_48h": "1" if seed % 3 else "0",
        "supplier_moq": str([2, 5, 10, 20][seed % 4]),
        "supplier_dropship": "1" if seed % 5 else "0",
        "supplier_cross_border": "1" if seed % 2 else "0",
        "supplier_note": "演示供应商数据，非真实调研；只用于评分链路联调",
        "sku": "DEMO-" + fixture["key"].upper().replace("-", "")[:12],
        "stock": str(80 + seed % 50),
        "brand": "No Brand",
        # 演示夹具的合规勾选：只用于跑通流程，不是检测报告；页面会标注 demo。
        "compliance_chemical_free": "1",
        "compliance_no_battery": "1",
        "compliance_no_carcinogen": "1",
        "compliance_not_dangerous": "1",
    })
    return fields


def _seed_product(fixture: dict, ws: str, images: bool) -> dict:
    ref = SOURCE_REF_PREFIX + fixture["key"]
    existing = db.query_one("SELECT id FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, ref))
    now = db.now_iso()
    if existing:
        product_id = existing["id"]
    else:
        product_id = db.execute(
            "INSERT INTO products (workspace_id, source_type, source_ref, title, category_id, cost_cny, weight_g, "
            "dims_json, status, is_test, created_at, updated_at) VALUES (?, 'manual', ?, ?, ?, ?, ?, ?, 'enriched', 1, ?, ?)",
            (ws, ref, fixture["title_zh"], fixture["category"], fixture["cost_cny"], fixture["weight_g"],
             json.dumps(fixture["dims_cm"], ensure_ascii=False), now, now),
        )
        events.emit("product.seeded_demo", "product", product_id,
                    {"key": fixture["key"], "is_test": 1, "source": "G2 demo fixture"}, actor="seed", workspace_id=ws)

    for key, value in _fields_of(fixture).items():
        row = db.query_one(
            "SELECT id FROM product_fields WHERE workspace_id = ? AND product_id = ? AND key = ?", (ws, product_id, key)
        )
        if row:
            db.execute("UPDATE product_fields SET value = ?, source = 'demo', confidence = 1.0, updated_at = ? WHERE id = ?",
                       (value, now, row["id"]))
        else:
            db.execute(
                "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at) "
                "VALUES (?, ?, ?, ?, 'demo', 1.0, ?)",
                (ws, product_id, key, value, now),
            )

    for key, value in (fixture.get("market") or {}).items():
        if value is None:
            continue
        store.save_market_inputs(product_id, {key: value}, actor="seed", workspace_id=ws, source="demo")

    if images:
        for label, block in (("main", 320), ("detail", 180)):
            path = settings.DATA_DIR / "uploads" / DEMO_WORKSPACE / f"p{product_id}-{label}.png"
            write_placeholder_png(path, 600, bytes((201, 166, 107)), bytes((247, 245, 240)),
                                  bytes((22, 40, 60)), min(200, block))
            asset = db.query_one(
                "SELECT id FROM media_assets WHERE workspace_id = ? AND product_id = ? AND path = ?", (ws, product_id, str(path))
            )
            if not asset:
                db.execute(
                    "INSERT INTO media_assets (workspace_id, product_id, kind, path, phash, origin, license_note, is_test, created_at) "
                    "VALUES (?, ?, 'image', ?, ?, 'generated', ?, 1, ?)",
                    (ws, product_id, str(path), f"demo-{product_id}-{label}",
                     "G2 演示占位图：纯色块，无商品内容，仅用于上架流程联调；非真实商品照片", db.now_iso()),
                )
    return {"product_id": product_id, "key": fixture["key"], "title": fixture["title_zh"]}


def reset_demo_listings(workspace_id: str = DEMO_WORKSPACE) -> int:
    """清掉该工作区演示商品的 W6 数据（只清 DEMO-SEED-G2 商品，不动 G1 货盘）。"""
    products = db.query("SELECT id FROM products WHERE workspace_id = ? AND source_ref LIKE ?",
                        (workspace_id, SOURCE_REF_PREFIX + "%"))
    removed = 0
    for product in products:
        listings = db.query("SELECT id FROM listings WHERE workspace_id = ? AND product_id = ?",
                            (workspace_id, product["id"]))
        for listing in listings:
            db.execute("DELETE FROM m3_listing_images WHERE workspace_id = ? AND listing_id = ?",
                       (workspace_id, listing["id"]))
            db.execute("DELETE FROM m3_listing_details WHERE workspace_id = ? AND listing_id = ?",
                       (workspace_id, listing["id"]))
            db.execute("DELETE FROM m3_listing_submissions WHERE workspace_id = ? AND listing_id = ?",
                       (workspace_id, listing["id"]))
            db.execute("DELETE FROM listing_events WHERE workspace_id = ? AND listing_id = ?",
                       (workspace_id, listing["id"]))
            db.execute("DELETE FROM tiktok_products WHERE workspace_id = ? AND product_id = ?",
                       (workspace_id, product["id"]))
            db.execute("DELETE FROM listings WHERE workspace_id = ? AND id = ?", (workspace_id, listing["id"]))
            removed += 1
    return removed


def seed(workspace_id: str = DEMO_WORKSPACE, reset: bool = False, images: bool = True,
         fixtures: list[dict] | None = None, reset_listings: bool = False) -> dict:
    fixtures = fixtures or FIXTURES
    db.init_db()
    store.ensure_tables()
    listing_store.ensure_schema()
    workspace.ensure_workspace(workspace_id, "G2 演示工作区（is_test=1）", is_test=True)

    if reset_listings:
        reset_demo_listings(workspace_id)

    if reset:
        db.execute("DELETE FROM selection_cards WHERE workspace_id = ?", (workspace_id,))
        db.execute("DELETE FROM selection_runs WHERE workspace_id = ?", (workspace_id,))
        rows = db.query("SELECT id FROM products WHERE workspace_id = ? AND source_ref LIKE ?", (workspace_id, SOURCE_REF_PREFIX + "%"))
        for row in rows:
            db.execute("DELETE FROM product_fields WHERE workspace_id = ? AND product_id = ?", (workspace_id, row["id"]))
            db.execute("DELETE FROM media_assets WHERE workspace_id = ? AND product_id = ?", (workspace_id, row["id"]))
            db.execute("DELETE FROM m2_market_inputs WHERE workspace_id = ? AND product_id = ?", (workspace_id, row["id"]))
            db.execute("DELETE FROM selection_cards WHERE workspace_id = ? AND product_id = ?", (workspace_id, row["id"]))
            db.execute("DELETE FROM products WHERE workspace_id = ? AND id = ?", (workspace_id, row["id"]))

    created = [_seed_product(f, workspace_id, images) for f in fixtures]
    events.emit("selection.demo_seeded", "workspace", workspace_id,
                {"count": len(created), "reset": reset, "is_test": 1}, actor="seed", workspace_id=workspace_id)
    return {"workspace_id": workspace_id, "count": len(created), "products": created,
            "note": "全部 is_test=1；页面与回执均标注演示夹具"}


def main() -> None:
    parser = argparse.ArgumentParser(description="G2 演示种子（20 条 is_test=1 商品）")
    parser.add_argument("--workspace", default=DEMO_WORKSPACE)
    parser.add_argument("--reset", action="store_true", help="先清掉该工作区里 DEMO-SEED-G2:* 的商品")
    parser.add_argument("--no-images", action="store_true", help="不生成占位图（只测计算时用）")
    parser.add_argument("--reset-listings", action="store_true", help="清掉演示商品的 Listing（W6 重跑用）")
    args = parser.parse_args()
    info = seed(args.workspace, reset=args.reset, images=not args.no_images, reset_listings=args.reset_listings)
    print(f"[seed] 工作区 {info['workspace_id']}：{info['count']} 条演示商品（is_test=1）")
    for item in info["products"][:5]:
        print(f"[seed]   #{item['product_id']} {item['title']}")
    print("[seed] 全部为演示夹具；真实货盘等 G1 products 交付")


if __name__ == "__main__":
    main()
