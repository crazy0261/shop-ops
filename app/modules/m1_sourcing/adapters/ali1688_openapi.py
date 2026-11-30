"""1688 开放平台适配器：真实关键词搜索 + 分销商详，统一成 RawProduct。

与旧的 `ali1688.py` 区别：
- 旧适配器抓 detail.1688.com HTML，容易被登录/反爬拦；
- 本适配器只走 gw.open.1688.com，无凭证直接报未配置，不编数据；
- 搜索结果字段有限，重量/尺寸/材质等缺失一律进 missing，等商详或人工补。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from modules.m1_sourcing.adapters.base import (
    BaseAdapter,
    RawImage,
    RawProduct,
    SourcingError,
    clean,
    decimal_str,
    dims_mm,
    int_or_none,
    price_ladder as parse_price_ladder,
    weight_g,
)
from modules.m1_sourcing.openapi1688 import client

LICENSE_NOTE = "1688 供应商图，仅内部档案；上架前需授权确认"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _attrs(value: Any) -> dict[str, str]:
    if isinstance(value, dict):
        return {str(key): str(item).strip() for key, item in value.items() if clean(item)}
    if isinstance(value, list):
        result: dict[str, str] = {}
        for item in value:
            if not isinstance(item, dict):
                continue
            key = clean(item.get("name") or item.get("key") or item.get("attributeName"))
            val = clean(item.get("value") or item.get("attributeValue") or item.get("text"))
            if key and val:
                result[str(key)] = str(val)
        return result
    return {}


def _supplier(item: dict) -> dict:
    result = {
        "supplier_id": clean(item.get("supplier_id")),
        "shop_name": clean(item.get("supplier_name")),
        "location": clean(item.get("ship_from")),
        "rating": item.get("rating"),
        "repeat_rate": item.get("repeat_rate"),
        "ship_48h": 1 if item.get("ship_48h") else (0 if item.get("ship_48h") is False else None),
        "dropship": 1 if item.get("is_one_psale") else (0 if item.get("is_one_psale") is False else None),
        "cross_border": None,
    }
    return {key: value for key, value in result.items() if value not in (None, "")}


def _search_to_raw(item: dict) -> RawProduct:
    offer_id = clean(item.get("offer_id"))
    if not offer_id:
        raise SourcingError(
            "1688 搜索结果缺 offer_id",
            "换一个关键词或检查账号是否拿到 offerId；不拿 openOfferId 冒充商品 ID",
            code="E_SRC_REF",
        )
    ladder = parse_price_ladder(item.get("price_ladder") or [])
    price_min = decimal_str(item.get("price_min"))
    price_max = decimal_str(item.get("price_max"))
    image = clean(item.get("image"))
    raw = dict(item.get("raw") or {})
    raw.setdefault("source", "1688_openapi_search")
    product = RawProduct(
        source_type="1688",
        source_ref=offer_id,
        title=clean(item.get("title")),
        detail_url=clean(item.get("detail_url")) or f"https://detail.1688.com/offer/{offer_id}.html",
        cost_cny=price_min,
        weight_g=None,
        dims=None,
        attrs={},
        images=[RawImage(url=image, origin="1688", license_note=LICENSE_NOTE)] if image else [],
        supplier_id=clean(item.get("supplier_id")),
        supplier_name=clean(item.get("supplier_name")),
        supplier=_supplier(item),
        price_ladder=ladder,
        price_min=price_min,
        price_max=price_max,
        moq=int_or_none(item.get("moq")),
        stock=int_or_none(item.get("stock")),
        shipping_from=clean(item.get("ship_from")),
        price_note="来自 1688 关键词搜索；阶梯价以商品详情为准",
        source_mode="openapi_search",
        collected_at=_now(),
        fields_source={key: "openapi" for key in ("title", "cost_cny", "moq", "images", "supplier", "ship_from")},
        raw=raw,
        adapter_note="1688 OpenAPI 关键词搜索；重量/尺寸/材质需补商详或人工核对",
    )
    return product.finalize()


def _detail_to_raw(detail: dict) -> RawProduct:
    offer_id = clean(detail.get("offer_id"))
    if not offer_id:
        raise SourcingError("1688 商详缺 offerId", "换一个商品或核对接口权限", code="E_SRC_REF")
    images = [RawImage(url=url, origin="1688", license_note=LICENSE_NOTE) for url in (detail.get("images") or []) if url]
    attrs = _attrs(detail.get("attributes"))
    weight_value = detail.get("weight")
    # 只有带单位的重量才转克；裸数字不猜单位。
    weight = weight_g(weight_value) if isinstance(weight_value, str) else None
    dims = dims_mm(attrs.get("尺寸") or attrs.get("长宽高") or attrs.get("规格"), "cm")
    raw = dict(detail.get("raw") or {})
    raw.setdefault("source", "1688_openapi_detail")
    product = RawProduct(
        source_type="1688",
        source_ref=offer_id,
        title=clean(detail.get("title")),
        detail_url=f"https://detail.1688.com/offer/{offer_id}.html",
        category_id=clean(detail.get("category_id")),
        category_path=clean(detail.get("category_path")),
        cost_cny=decimal_str(detail.get("price_min")),
        weight_g=weight,
        dims=dims,
        attrs=attrs,
        attr_confidence={key: 0.85 for key in attrs},
        images=images,
        supplier_id=clean(detail.get("supplier_id")),
        supplier_name=clean(detail.get("supplier_name")),
        supplier=_supplier(detail),
        price_min=decimal_str(detail.get("price_min")),
        price_max=decimal_str(detail.get("price_max")),
        moq=int_or_none(detail.get("moq")),
        stock=int_or_none(detail.get("stock")),
        shipping_from=clean(detail.get("ship_from")),
        source_mode="openapi_detail",
        collected_at=_now(),
        fields_source={key: "openapi" for key in ("title", "cost_cny", "images", "supplier", "moq", "category_id")},
        raw=raw,
        adapter_note="1688 OpenAPI 分销商详；缺字段保持 NULL",
    )
    return product.finalize()


class Ali1688OpenApiAdapter(BaseAdapter):
    name = "ali1688_openapi"
    label = "1688 开放平台"
    source_type = "1688"
    capabilities = ("keyword_search", "product_detail", "openapi", "read_only")
    note = "关键词搜索 + 分销商详；无凭证直接报未配置，不抓网页、不编候选"

    def fetch(self, ref: Any) -> RawProduct:
        products = self.fetch_many(ref)
        if not products:
            raise SourcingError("没有匹配的 1688 商品", "换关键词或调整筛选", code="E_SRC_EMPTY")
        return products[0]

    def fetch_many(self, ref: Any) -> list[RawProduct]:
        payload = ref if isinstance(ref, dict) else {"mode": "detail", "offer_ids": [ref]}
        mode = str(payload.get("mode") or "search").lower()
        if mode in {"search", "keyword"} and payload.get("items"):
            return [_search_to_raw(item) for item in payload["items"] if isinstance(item, dict)]
        if mode in {"detail_items", "detail_preview"} and payload.get("items"):
            return [_detail_to_raw(item) for item in payload["items"] if isinstance(item, dict)]
        if mode in {"search", "keyword"}:
            keyword = clean(payload.get("keyword") or payload.get("q"))
            if not keyword:
                raise SourcingError("缺少搜索关键词", "输入关键词后再搜索", code="E_SRC_PARAM")
            result = client.search_products(
                keyword,
                page=int_or_none(payload.get("page")) or 1,
                page_size=int_or_none(payload.get("page_size")) or 20,
                price_min=payload.get("price_min"),
                price_max=payload.get("price_max"),
                category_ids=payload.get("category_ids"),
                filters=payload.get("filters"),
            )
            return [_search_to_raw(item) for item in result.get("items") or []]
        if mode in {"detail", "offer", "offers"}:
            ids = payload.get("offer_ids") or payload.get("urls") or payload.get("ids") or []
            if isinstance(ids, (str, int)):
                ids = [ids]
            out = []
            for offer_id in ids:
                detail = client.get_product_detail(str(offer_id))
                out.append(_detail_to_raw(detail))
            return out
        raise SourcingError(f"未知 1688 适配器模式：{mode}", "search / detail / items", code="E_SRC_PARAM")
