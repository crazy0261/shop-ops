"""自有货盘 / ERP 共用的文件型适配器：同一套表格解析，只换列映射。"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from config import settings
from modules.m1_sourcing.adapters.base import (
    BaseAdapter,
    RawImage,
    RawProduct,
    SourcingError,
    bool_tri,
    clean,
    decimal_str,
    dims_mm,
    int_or_none,
    looks_like_url,
    price_ladder as parse_price_ladder,
    rate_or_none,
    weight_g,
)
from modules.m1_sourcing.adapters.sheet_reader import read_rows, split_images


@lru_cache(maxsize=4)
def load_mapping(relative_path: str) -> dict:
    path = settings.ROOT / relative_path
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SourcingError(
            f"列映射文件不存在：{path}",
            "确认 config/ 下的 mapping 文件在；或把新的映射文件路径传进 mapping_file",
            code="E_SRC_MAPPING_FILE",
        ) from exc
    except json.JSONDecodeError as exc:
        raise SourcingError(f"列映射不是合法 JSON：{path}", "检查逗号与引号", code="E_SRC_MAPPING_FILE") from exc


class SheetFileAdapter(BaseAdapter):
    mapping_file = ""
    default_confidence = 0.95

    @property
    def mapping(self) -> dict:
        return load_mapping(self.mapping_file)

    def resolve_path(self, ref: Any) -> Path:
        raw_path = None
        if isinstance(ref, dict):
            raw_path = ref.get("path") or ref.get("file")
        elif isinstance(ref, str):
            raw_path = ref
        text = clean(raw_path)
        if text is None:
            raise SourcingError(
                f"{self.label} 需要文件路径",
                "传 {path:'data/fixtures/xxx.csv'} 或直接在页面里选夹具文件",
                code="E_SRC_REF",
            )
        path = Path(text.replace("\\", "/")).expanduser()
        if not path.is_absolute():
            path = settings.ROOT / path
        if not path.exists():
            raise SourcingError(
                f"文件不存在：{path}",
                "把货盘文件放到 data/ 下并传相对路径；路径不要写 ~ 以外的变量",
                code="E_SRC_FILE_MISSING",
            )
        if path.stat().st_size > 30 * 1024 * 1024:
            raise SourcingError(
                f"文件太大（>30MB）：{path.name}",
                "拆成多个文件，或先删掉无用列再导入",
                code="E_SRC_FILE_TOO_BIG",
            )
        return path

    def _image_defaults(self, ref: Any) -> dict:
        """文件型货源默认图片来自 `own`；夹具可用 image_origin/license_note 覆盖为 AI 生成。"""
        defaults = dict(self.mapping.get("defaults") or {})
        if isinstance(ref, dict):
            if ref.get("image_origin"):
                defaults["origin"] = str(ref["image_origin"])
            if ref.get("license_note"):
                defaults["license_note"] = str(ref["license_note"])
        defaults.setdefault("origin", "own")
        defaults.setdefault("license_note", "")
        return defaults

    def fetch_many(self, ref: Any) -> list[RawProduct]:
        path = self.resolve_path(ref)
        rows = read_rows(path, self.mapping)
        image_defaults = self._image_defaults(ref)
        products = [self._to_raw(row, path, image_defaults) for row in rows]
        # 同一批里 source_ref 重复，交给导入预览判冲突，这里不静默合并
        return products

    def fetch(self, ref: Any) -> RawProduct:
        if isinstance(ref, dict) and ref.get("row_no"):
            path = self.resolve_path(ref)
            rows = read_rows(path, self.mapping)
            image_defaults = self._image_defaults(ref)
            for row in rows:
                if int(row.get("_row_no")) == int(ref["row_no"]):
                    return self._to_raw(row, path, image_defaults)
            raise SourcingError(f"第 {ref['row_no']} 行不存在", "重新预览整个文件，别只盯旧行号")
        products = self.fetch_many(ref)
        if len(products) != 1:
            raise SourcingError(
                f"{self.label} 一次读到 {len(products)} 行，fetch() 只能返回单条",
                "批量导入用 fetch_many()；界面上的「预览导入」走的就是批量入口",
                code="E_SRC_NOT_SINGLE",
            )
        return products[0]

    def _to_raw(self, row: dict, path: Path, image_defaults: dict | None = None) -> RawProduct:
        mapping = self.mapping
        defaults = image_defaults or (mapping.get("defaults") or {})
        prefix = mapping.get("source_ref_prefix") or self.name
        source_ref = clean(row.get("source_ref")) or f"{prefix}:{path.stem}:{row.get('_row_no')}"
        attrs = {k: v for k, v in (row.get("attrs") or {}).items() if clean(v)}
        confidence = float(mapping.get("default_confidence", self.default_confidence))

        images: list[RawImage] = []
        for item in split_images(row.get("image"))[:6]:
            if looks_like_url(item):
                images.append(RawImage(url=item, origin=defaults.get("origin", "own"), license_note=defaults.get("license_note", "")))
                continue
            candidate = Path(item.replace("\\", "/"))
            if not candidate.is_absolute():
                candidate = (path.parent / candidate).resolve()
            if candidate.exists() and candidate.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
                images.append(RawImage(path=str(candidate), origin=defaults.get("origin", "own"), license_note=defaults.get("license_note", "")))

        freight_raw = clean(row.get("freight"))
        freight: dict = {}
        if freight_raw:
            try:
                parsed = json.loads(freight_raw) if freight_raw.startswith("{") else None
            except json.JSONDecodeError:
                parsed = None
            freight = parsed if isinstance(parsed, dict) else {"raw": freight_raw}
        supplier = {
            "supplier_id": clean(row.get("supplier_id")),
            "shop_name": clean(row.get("supplier_name")),
            "rating": rate_or_none(row.get("supplier_rating")),
            "repeat_rate": rate_or_none(row.get("supplier_repeat_rate")),
            "ship_48h": bool_tri(row.get("supplier_ship_48h")),
            "dropship": bool_tri(row.get("supplier_dropship")),
            "cross_border": bool_tri(row.get("supplier_cross_border")),
            "source_mode": "file",
        }
        supplier = {k: v for k, v in supplier.items() if v not in (None, "")}
        ladder = parse_price_ladder(row.get("price_ladder"))
        dims_unit = str(mapping.get("dims_unit") or "mm")
        product = RawProduct(
            source_type=self.source_type,
            source_ref=source_ref,
            title=clean(row.get("title")),
            category_path=clean(row.get("category_path")),
            category_id=clean(row.get("category_id")),
            cost_cny=decimal_str(row.get("cost_cny")),
            title_en=clean(row.get("title_en")),
            detail_url=clean(row.get("detail_url")),
            weight_g=weight_g(row.get("weight_g")),
            dims=dims_mm(row.get("dims"), dims_unit),
            attrs=attrs,
            attr_confidence={key: confidence for key in attrs},
            images=images,
            shipping_from=clean(row.get("shipping_from")),
            supplier_id=clean(row.get("supplier_id")),
            supplier_name=clean(row.get("supplier_name")),
            supplier=supplier,
            price_ladder=ladder,
            moq=int_or_none(row.get("moq")),
            stock=int_or_none(row.get("stock")),
            freight=freight,
            pack_qty=int_or_none(row.get("pack_qty")),
            video_url=clean(row.get("video_url")),
            source_mode="file",
            fields_source={key: "file" for key in (
                "title", "cost_cny", "weight_g", "dims", "price_ladder", "moq", "stock", "supplier"
            )},
            raw={"row_no": row.get("_row_no"), "file": str(path)},
            adapter_note=mapping.get("label") or self.label,
        )
        return product.finalize()
