"""测试货盘夹具：生成三套货源（自有 CSV / ERP CSV / 1688 离线 JSON）+ 100 条商品。

用途：
- 无网络、无 1688 权限时也能把 W3→W4 全链路跑通；
- 全部数据 is_test=1，图片 origin=generated，只用于本地演示，不可上架。

命令：
    python -m modules.m1_sourcing.fixtures --build
    python -m modules.m1_sourcing.fixtures --seed
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from decimal import Decimal
from pathlib import Path

from config import settings

IMAGE_FILES = {
    "storage_box": "images/storage_box.jpg",
    "shelf": "images/shelf.jpg",
    "car_organizer": "images/car_organizer.jpg",
    "kitchen_rack": "images/kitchen_rack.jpg",
    "pet_bed": "images/pet_bed.jpg",
    "folding_chair": "images/folding_chair.jpg",
}

FAMILIES = [
    {
        "name": "折叠收纳箱", "category": "家居收纳/收纳箱", "category_id": "home_storage",
        "image": "storage_box", "materials": ["PP", "牛津布"], "colors": ["米白", "深灰", "雾蓝"],
        "sizes": [("30L", (40, 30, 25), 680), ("45L", (52, 38, 32), 920), ("66L", (60, 42, 36), 1180)],
        "cost": Decimal("12.80"), "step": Decimal("2.40"),
    },
    {
        "name": "竹制折叠置物架", "category": "家居收纳/置物架", "category_id": "home_shelf",
        "image": "shelf", "materials": ["竹", "松木"], "colors": ["原木色", "胡桃色"],
        "sizes": [("三层", (60, 30, 90), 2100), ("四层", (60, 30, 120), 2600), ("两层", (50, 28, 60), 1600)],
        "cost": Decimal("38.00"), "step": Decimal("4.50"),
    },
    {
        "name": "车载夹缝收纳盒", "category": "汽车用品/车载收纳", "category_id": "auto_storage",
        "image": "car_organizer", "materials": ["牛津布", "皮革"], "colors": ["深灰", "黑色"],
        "sizes": [("标准", (30, 18, 25), 420), ("加宽", (35, 20, 28), 520), ("加大", (40, 22, 30), 610)],
        "cost": Decimal("15.50"), "step": Decimal("3.20"),
    },
    {
        "name": "厨房双层置物架", "category": "厨房用品/台面架", "category_id": "kitchen_rack",
        "image": "kitchen_rack", "materials": ["不锈钢", "碳钢"], "colors": ["银灰", "奶白"],
        "sizes": [("小号", (40, 25, 35), 900), ("中号", (50, 30, 40), 1250), ("大号", (60, 35, 45), 1600)],
        "cost": Decimal("22.00"), "step": Decimal("5.60"),
    },
    {
        "name": "毛绒宠物窝", "category": "宠物用品/宠物窝", "category_id": "pet_bed",
        "image": "pet_bed", "materials": ["短毛绒", "羊羔绒"], "colors": ["米白", "浅咖"],
        "sizes": [("40cm", (40, 40, 20), 600), ("50cm", (50, 50, 22), 900), ("60cm", (60, 60, 25), 1300)],
        "cost": Decimal("18.00"), "step": Decimal("6.20"),
    },
    {
        "name": "户外折叠椅", "category": "户外用品/折叠椅", "category_id": "outdoor_chair",
        "image": "folding_chair", "materials": ["铝合金+帆布", "钢架+牛津布"], "colors": ["军绿", "卡其"],
        "sizes": [("低背", (45, 40, 65), 2800), ("中背", (50, 45, 70), 3200), ("高背", (55, 50, 75), 3600)],
        "cost": Decimal("45.00"), "step": Decimal("8.80"),
    },
]

SHIP_FROM = ["义乌", "宁波", "深圳", "佛山", "泉州"]


def build(root: Path | None = None) -> dict:
    """生成三套夹具。root 可指向临时目录（测试用），默认 data/fixtures。"""
    target = Path(root) if root else settings.ROOT / "data" / "fixtures"
    target.mkdir(parents=True, exist_ok=True)
    _ensure_images(target)

    products = _products()
    own = [p for p in products if p["source"] == "own"]
    erp = [p for p in products if p["source"] == "erp"]
    ali = [p for p in products if p["source"] == "ali"]

    _write_csv(
        target / "own_sheet.csv",
        ["商品编码", "商品名称", "类目", "类目ID", "成本价", "重量(g)", "尺寸", "材质", "颜色",
         "包装数量", "承重(kg)", "原产国", "发货地", "主图", "供应商ID", "供应商名称",
         "阶梯价", "起批量", "库存", "运费JSON", "商品链接"],
        [
            [p["sku"], p["title"], p["category"], p["category_id"], p["cost"], p["weight"], p["dims"],
             p["attrs"].get("material"), p["attrs"].get("color"), p["attrs"].get("package_qty"),
             p["attrs"].get("max_load_kg"), p["attrs"].get("origin_country"), p["shipping_from"],
             p["image"], p["supplier_id"], p["supplier_name"], _ladder_text(p["price_ladder"]),
             p["moq"], p["stock"], json.dumps(p["freight"], ensure_ascii=False), ""]
            for p in own
        ],
    )
    _write_csv(
        target / "erp_export.csv",
        ["seller_sku", "product_name", "category_path", "category_id", "purchase_cost", "gross_weight_g",
         "package_size", "material", "color", "pcs_per_carton", "max_load_kg", "origin_country",
         "warehouse", "image_url", "supplier_id", "supplier_name", "price_ladder", "moq", "stock",
         "freight_json", "detail_url"],
        [
            [p["sku"], p["title"], p["category"], p["category_id"], p["cost"], p["weight"], p["dims"],
             p["attrs"].get("material"), p["attrs"].get("color"), p["attrs"].get("package_qty"),
             p["attrs"].get("max_load_kg"), p["attrs"].get("origin_country"), p["shipping_from"],
             p["image"], p["supplier_id"], p["supplier_name"], _ladder_text(p["price_ladder"]),
             p["moq"], p["stock"], json.dumps(p["freight"], ensure_ascii=False), ""]
            for p in erp
        ],
    )

    suppliers = _supplier_rows()
    snapshot = {
        "captured_at": "2026-11-24T01:00:00+08:00",
        "note": "1688 离线样例：结构化快照，非实时抓取，仅用于无权限时的链路验收",
        "license_note": "AI 生成测试图，仅本地演示，不可上架",
        "attr_confidence": 0.85,
        "suppliers": suppliers,
        "items": [
            {
                "offer_id": p["sku"],
                "detail_url": p["detail_url"],
                "title": p["title"],
                "category_path": p["category"],
                "category_id": p["category_id"],
                "price_ladder": p["price_ladder"],
                "price": p["cost"],
                "moq": p["moq"],
                "stock": p["stock"],
                "stock_json": p["stock_json"],
                "freight": p["freight"],
                "weight": f"{p['weight']}g",
                "dims": p["dims"],
                "attrs": p["attrs"],
                "images": [p["image"]],
                "shipping_from": p["shipping_from"],
                "supplier_id": p["supplier_id"],
                "supplier_name": p["supplier_name"],
                "supplier": p["supplier"],
                "skus": p["skus"],
                "source_mode": "fixture",
                "collected_at": "2026-11-24T01:00:00+08:00",
                "price_note": "测试阶梯价（fixture），非真实采购报价",
            }
            for p in ali
        ],
    }
    (target / "ali1688_snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "root": str(target),
        "own": len(own),
        "erp": len(erp),
        "ali1688": len(ali),
        "total": len(products),
        "images": len(IMAGE_FILES),
    }


def _ladder_text(ladder: list[dict]) -> str:
    """CSV 里的阶梯价：min-max:price;...，没有上限写 min+。"""
    parts = []
    for tier in ladder:
        upper = tier.get("max_qty")
        parts.append(f"{tier['min_qty']}-{upper if upper is not None else ''}:{tier['price']}")
    return ";".join(parts)


def _supplier_rows() -> list[dict]:
    """六家测试供应商；五项评分全部 NULL，禁止补默认分。"""
    names = ["家居收纳", "车载用品", "厨房置物", "宠物用品", "户外用品", "综合货源"]
    return [
        {
            "supplier_id": f"SUP-{i + 1:03d}",
            "shop_name": f"示例供应商 · {name}",
            "location": SHIP_FROM[i % len(SHIP_FROM)],
            "shop_url": f"https://example.invalid/supplier/SUP-{i + 1:03d}",
            "rating": None,
            "repeat_rate": None,
            "ship_48h": None,
            "dropship": None,
            "cross_border": None,
            "source_mode": "fixture",
        }
        for i, name in enumerate(names)
    ]


def seed(workspace_id: str = "demo", root: Path | None = None) -> dict:
    """通过真实适配器 + 导入服务落库；重复执行只更新不新建。"""
    from modules.m1_sourcing import service

    target = Path(root) if root else settings.ROOT / "data"
    fixtures = build(settings.ROOT / "data" / "fixtures" if root is None else target / "fixtures")
    base = settings.ROOT / "data" / "fixtures" if root is None else target / "fixtures"
    results = {}
    for adapter_name, ref in (
        ("own_sheet", {
            "path": str(base / "own_sheet.csv"),
            "image_origin": "generated",
            "license_note": "AI 生成测试图，仅本地演示，不可上架",
        }),
        ("erp", {
            "path": str(base / "erp_export.csv"),
            "image_origin": "generated",
            "license_note": "AI 生成测试图，仅本地演示，不可上架",
        }),
        ("ali1688", {"mode": "fixture"}),
    ):
        results[adapter_name] = service.commit(adapter_name, ref, workspace_id=workspace_id, actor="seed")
    return {"fixtures": fixtures, "imports": {name: payload["summary"] for name, payload in results.items()}}


def _products() -> list[dict]:
    out: list[dict] = []
    for index in range(100):
        family = FAMILIES[index % len(FAMILIES)]
        family_index = index % len(FAMILIES)
        variant = index // len(FAMILIES)
        size_label, dims_cm, weight = family["sizes"][variant % len(family["sizes"])]
        material = family["materials"][index % len(family["materials"])]
        color = family["colors"][index % len(family["colors"])]
        cost = (family["cost"] + family["step"] * Decimal(variant % 5)).quantize(Decimal("0.01"))
        style_label = ["基础款", "加厚款", "升级款", "轻量款"][variant % 4]
        title = f"示例 · {family['name']} {size_label} {color} {material} {style_label}"
        attrs = {
            "material": material,
            "color": color,
            "package_qty": str([1, 2, 4, 6][index % 4]),
            "origin_country": "中国",
        }
        if family["category_id"] == "outdoor_chair":
            attrs["max_load_kg"] = str(80 + (variant % 3) * 20)
        dims_text = f"{dims_cm[0]}*{dims_cm[1]}*{dims_cm[2]}cm"
        if index < 34:
            source, sku = "own", f"OWN-{index + 1:04d}"
        elif index < 67:
            source, sku = "erp", f"ERP-{index + 1:04d}"
        else:
            source, sku = "ali", f"68{index + 1:09d}"

        supplier_id = f"SUP-{family_index + 1:03d}"
        supplier_name = f"示例供应商 · {['家居收纳', '车载用品', '厨房置物', '宠物用品', '户外用品', '综合货源'][family_index]}"
        ladder = [
            {"min_qty": 1, "max_qty": 9, "price": f"{cost:.2f}"},
            {"min_qty": 10, "max_qty": 99, "price": f"{(cost * Decimal('0.95')).quantize(Decimal('0.01')):.2f}"},
            {"min_qty": 100, "max_qty": None, "price": f"{(cost * Decimal('0.90')).quantize(Decimal('0.01')):.2f}"},
        ]
        stock = 500 + (index % 5) * 260
        variants = [
            {
                "variant_name": size_label,
                "merchant_sku": f"{sku}-{size_label}",
                "stock": stock,
                "price": f"{cost:.2f}",
                "promo_price": None,
                "position": 0,
            }
        ]
        out.append({
            "source": source,
            "sku": sku,
            "title": title,
            "category": family["category"],
            "category_id": family["category_id"],
            "cost": f"{cost:.2f}",
            "weight": weight + (variant % 3) * 30,
            "dims": dims_text,
            "attrs": attrs,
            "shipping_from": SHIP_FROM[index % len(SHIP_FROM)],
            "image": IMAGE_FILES[family["image"]],
            "supplier_id": supplier_id,
            "supplier_name": supplier_name,
            "supplier": {
                "supplier_id": supplier_id,
                "shop_name": supplier_name,
                "location": SHIP_FROM[index % len(SHIP_FROM)],
                "shop_url": f"https://example.invalid/supplier/{supplier_id}",
                "source_mode": "fixture",
            },
            "price_ladder": ladder,
            "moq": [1, 2, 5][index % 3],
            "stock": stock,
            "stock_json": {"warehouse": "测试仓", "available": stock},
            "freight": {
                "template_id": "TEST-FREIGHT-001",
                "first_fee": "6.00",
                "first_weight_g": 1000,
                "additional_fee": "2.00",
                "additional_weight_g": 1000,
                "note": "测试运费模板，非真实报价",
            },
            "skus": variants,
            "variants": variants,
            "detail_url": f"https://detail.1688.com/offer/{sku}.html" if source == "ali" else "",
            "source_mode": "fixture",
        })
    return out


def _ensure_images(target: Path) -> None:
    """把 6 张占位图复制到夹具目录。

    来源顺序：data/fixtures/images（本机已派生）→ docs/模板库/示例图（随包分发的教学示例）。
    两处都没有就报错；不联网下载、不凭空造图。
    """
    source_dirs = (
        settings.ROOT / "data" / "fixtures" / "images",
        settings.ROOT / "docs" / "模板库" / "示例图",
    )
    target_images = target / "images"
    target_images.mkdir(parents=True, exist_ok=True)
    for name in IMAGE_FILES.values():
        filename = Path(name).name
        dest = target_images / filename
        if dest.exists():
            continue
        src = next((folder / filename for folder in source_dirs if (folder / filename).exists()), None)
        if src is None:
            raise FileNotFoundError(
                f"缺测试图：{filename}；把 6 张占位图放到 docs/模板库/示例图/，"
                "或改用真实货源导入（data/ 不进分享包，故示例图随模板库分发）"
            )
        shutil.copy2(src, dest)


def _write_csv(path: Path, headers: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(["" if value is None else value for value in row])


def main() -> None:
    parser = argparse.ArgumentParser(description="G1 测试货盘夹具")
    parser.add_argument("--build", action="store_true", help="只生成夹具文件")
    parser.add_argument("--seed", action="store_true", help="生成夹具并导入演示库（is_test=1）")
    parser.add_argument("--workspace", default="demo")
    args = parser.parse_args()
    if args.seed:
        print(json.dumps(seed(args.workspace), ensure_ascii=False, indent=2))
    elif args.build:
        print(json.dumps(build(), ensure_ascii=False, indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
