"""1688 开放平台 · 只读选品客户端。

边界（硬）：
- 只读。这里没有下单、付款、改价、退款申请、地址修改。
- 凭证只从 `.env` 读；不进数据库、不进日志、不进页面。
- 未配置时 `configured=False`，调用抛 E_SRC_UNAVAILABLE，返回空结果，**不编候选**。

签名口径（1688 OpenAPI 2.0）：
1. 参数按 key 升序，拼成 `key1value1key2value2...`；数组/对象用紧凑 JSON
2. 用 appSecret 做 HMAC-SHA1，十六进制大写，作为 `_aop_signature`
3. URL 形如 `{base}/param2/1/{namespace}/{apiName}/{appKey}`
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Any

from config import settings
from core.errors import AppError

DEFAULT_SEARCH_API = "com.alibaba.fenxiao/product.keywords.search"
DEFAULT_DETAIL_API = "com.alibaba.fenxiao/alibaba.fenxiao.productInfo.get"


def _mask(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 6:
        return "***"
    return value[:4] + "…" + value[-3:]


def _param_value(value: Any) -> str:
    """1688 签名与请求共用的参数序列化；数组/对象不能变成 Python repr。"""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def sign(params: dict[str, Any], secret: str, url_path: str = "") -> str:
    """1688 OpenAPI 2.0 签名：urlPath + 按 key 排序的 key+value。

    官方示例：
    urlPath=param2/1/system/currentTime/1000000，a=1，b=2
    -> 33E54F4F7B989E3E0E912D3FBD2F1A03CA7CCE88
    """
    parts = []
    for key in sorted(params):
        value = params[key]
        if value is None or key == "_aop_signature":
            continue
        parts.append(f"{key}{_param_value(value)}")
    path = (url_path or "").lstrip("/")
    payload = (path + "".join(parts)).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha1).hexdigest().upper()


def _path_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).replace("，", ",").split(",") if item.strip()]


def _first(mapping: Any, *paths: str) -> Any:
    if not isinstance(mapping, dict):
        return None
    for path in paths:
        node: Any = mapping
        for part in path.split("."):
            if not isinstance(node, dict):
                node = None
                break
            node = node.get(part)
        if node not in (None, "", [], {}):
            return node
    return None


def _number(value: Any) -> float | None:
    if value in (None, "", [], {}):
        return None
    try:
        number = float(str(value).replace(",", "").replace("¥", "").replace("￥", ""))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _int(value: Any) -> int | None:
    number = _number(value)
    return int(round(number)) if number is not None else None


def _decimal(value: Any) -> str | None:
    number = _number(value)
    return f"{number:.2f}" if number is not None else None


def _text(value: Any) -> str | None:
    if value in (None, "", [], {}):
        return None
    text = str(value).strip()
    return text or None


def _tag_labels(value: Any) -> list[str]:
    if not value:
        return []
    items = value if isinstance(value, list) else [value]
    labels: list[str] = []
    for item in items:
        if isinstance(item, dict):
            label = _first(item, "name", "tagName", "desc", "title", "serviceName", "code")
        else:
            label = item
        text = _text(label)
        if text and text not in labels:
            labels.append(text)
    return labels


def _find_result(body: Any) -> Any:
    """不同 solution 的 result 包裹层级不一样，按已知形状由浅到深取。"""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except Exception:
            return None
    if isinstance(body, list):
        return body
    if not isinstance(body, dict):
        return None
    for key in ("result", "data"):
        node = body.get(key)
        if isinstance(node, list):
            return node
        if isinstance(node, dict):
            for nested in ("result", "data", "list", "items", "offerList", "productList"):
                value = node.get(nested)
                if isinstance(value, list):
                    return value
            for nested in ("result", "data"):
                value = node.get(nested)
                if isinstance(value, list):
                    return value
    for key in ("list", "items", "offerList", "productList"):
        value = body.get(key)
        if isinstance(value, list):
            return value
    return None


def normalize_search_item(item: dict) -> dict:
    """把 keywordQuery / product.keywords.search / jxhy 的差异字段收成一套卡片字段。

    只做字段改名与层级展开，不做价格/销量/评分推测；没有的字段保持 None。
    """
    company = item.get("companyInfo") or item.get("sellerInfo") or {}
    price_obj = item.get("offerPrice") or item.get("priceInfo") or {}
    image_obj = item.get("offerImage") or item.get("imageInfo") or {}
    quality = item.get("qualityEvaluation") or item.get("sellerDataInfo") or {}

    offer_id = _text(_first(item, "offerId", "productId", "id", "offerID"))
    open_offer_id = _text(_first(item, "openOfferId", "open_offer_id"))
    title = _text(_first(item, "subject", "title", "productTitle", "name"))
    image = _text(_first(image_obj, "imageUrl", "url", "mainImage"))
    if not image:
        images = item.get("images") or item.get("imageList") or []
        if isinstance(images, list) and images:
            first = images[0]
            image = _text(first.get("url") if isinstance(first, dict) else first)

    # 分销价格字段在不同 solution 里名字不同；先收集所有可用报价，再按数值取区间。
    # 不能把 consignPrice 当 min、priceUnderLine 当 max 直接拼，否则会出现 ¥33.00 – ¥21.00。
    raw_prices = [
        _decimal(_first(price_obj, key))
        for key in (
            "price", "consignPrice", "priceUnderLine", "multipleConsignPrice",
            "promotionPrice", "minPrice", "maxPrice", "marketPrice",
            "priceRange.min", "priceRange.max", "priceInfo.price",
        )
    ]
    price_values = [float(value) for value in raw_prices if value is not None]
    price = f"{min(price_values):.2f}" if price_values else None
    market_price = f"{max(price_values):.2f}" if price_values else None
    ladder: list[dict] = []
    quantity_price = _first(price_obj, "quantityPrice", "priceRanges", "ladderPrice")
    if isinstance(quantity_price, dict):
        quantity_price = [quantity_price]
    if isinstance(quantity_price, list):
        for tier in quantity_price:
            if not isinstance(tier, dict):
                continue
            min_qty = _int(_first(tier, "beginAmount", "minQuantity", "startQuantity", "min", "begin"))
            tier_price = _decimal(_first(tier, "price", "unitPrice", "consignPrice", "value"))
            if min_qty and tier_price:
                ladder.append({"min_qty": min_qty, "max_qty": _int(_first(tier, "endAmount", "maxQuantity", "max", "end")), "price": tier_price})

    province = _text(_first(company, "province", "provinceName"))
    city = _text(_first(company, "city", "cityName"))
    location = "".join(part for part in (province, city) if part) or None
    tags = _tag_labels(_first(item, "offerIdentities", "tagInfoList", "tags"))
    services = _tag_labels(_first(item, "offerTradeServiceInfo", "tradeServices", "serviceTags"))
    tags.extend(service for service in services if service not in tags)

    detail_url = None
    if offer_id and str(offer_id).isdigit():
        detail_url = f"https://detail.1688.com/offer/{offer_id}.html"

    return {
        "offer_id": offer_id,
        "open_offer_id": open_offer_id,
        "display_id": offer_id or open_offer_id,
        "detail_url": detail_url,
        "title": title,
        "image": image,
        "price_min": price,
        "price_max": market_price if market_price and price and market_price != price else price,
        "price_ladder": ladder,
        "moq": _int(_first(item, "quantityBegin", "minOrderQuantity", "beginQuantity", "moq")),
        "unit": _text(_first(item, "unit", "saleUnit")),
        "stock": _int(_first(item, "amount", "stock", "quantity", "canBookedAmount")),
        "supplier_id": _text(_first(company, "userId", "companyId", "sellerId", "memberId")),
        "supplier_name": _text(_first(company, "companyName", "shopName", "loginId", "sellerNick")),
        "ship_from": location,
        "rating": _number(_first(quality, "compositeScore", "tradeScore", "score"))
        or _number(_first(company, "compositeScore", "tradeScore", "score")),
        "repeat_rate": _number(_first(company, "shopRepurchaseRate", "repeatPurchasePercent", "repeatRate")),
        "tags": tags,
        "is_one_psale": bool(_first(item, "isOnePsale", "isOnePsaleFreePostage") or "一件代发" in tags),
        "is_free_postage": bool(_first(item, "isFreePostage", "freePostage") or "包邮" in tags),
        "ship_48h": bool(_first(item, "is48HoursShip", "shipIn48Hours") or "48小时发货" in tags),
        "raw": item,
    }


def normalize_detail(body: Any) -> dict:
    """把分销商详的多层返回压成选品台详情可用的字段。"""
    result = body
    for _ in range(3):
        if isinstance(result, dict) and isinstance(result.get("result"), dict):
            result = result["result"]
        else:
            break
    item = result if isinstance(result, dict) else {}
    info = item.get("productInfo") or item.get("offerDetail") or item.get("product") or item
    sale = _first(info, "productSaleInfo", "saleInfo", "offerPrice") or {}
    images: list[str] = []
    raw_images = _first(info, "imageList", "images", "offerImage") or []
    if isinstance(raw_images, dict):
        raw_images = [raw_images]
    if isinstance(raw_images, list):
        for image in raw_images:
            url = _text(image.get("url") if isinstance(image, dict) else image)
            if url and url not in images:
                images.append(url)
    main_image = _text(_first(info, "offerImage.imageUrl", "mainImage", "imageUrl"))
    if main_image and main_image not in images:
        images.insert(0, main_image)

    offer_id = _text(_first(info, "offerId", "productId", "id", "offerID"))
    title = _text(_first(info, "subject", "title", "name"))
    supplier = info.get("companyInfo") or info.get("sellerInfo") or {}
    return {
        "offer_id": offer_id,
        "title": title,
        "images": images,
        "price_min": _decimal(_first(sale, "consignPrice", "price", "minPrice", "fenxiaoSaleInfo.price")),
        "price_max": _decimal(_first(sale, "priceUnderLine", "maxPrice", "marketPrice")),
        "moq": _int(_first(sale, "startQuantity", "minOrderQuantity", "quantityBegin", "fenxiaoSaleInfo.startQuantity")),
        "stock": _int(_first(sale, "amount", "stock", "canBookedAmount")),
        "unit": _text(_first(sale, "unit", "saleUnit")),
        "supplier_id": _text(_first(supplier, "userId", "companyId", "sellerId")),
        "supplier_name": _text(_first(supplier, "companyName", "shopName", "loginId", "sellerNick")),
        "ship_from": _text(_first(info, "shippingInfo.location", "shipFrom", "location")),
        "weight": _first(info, "offerWeight", "weight", "weightInfo"),
        "attributes": _first(info, "productAttribute", "attributes", "attributeList") or {},
        "category_id": _text(_first(info, "categoryId", "categoryID")),
        "category_path": _text(_first(info, "categoryName", "categoryPath")),
        "raw": item,
    }


class Ali1688OpenAPI:
    """最小只读客户端。业务层只通过这里访问 1688。"""

    def __init__(self) -> None:
        self.app_key = settings.ALI1688_APP_KEY
        self.app_secret = settings.ALI1688_APP_SECRET
        self.access_token = settings.ALI1688_ACCESS_TOKEN
        self.base = settings.ALI1688_API_BASE.rstrip("/")
        self.timeout = settings.ALI1688_TIMEOUT
        self.search_api = settings.ALI1688_SEARCH_API or DEFAULT_SEARCH_API
        self.detail_api = settings.ALI1688_DETAIL_API or DEFAULT_DETAIL_API

    @property
    def configured(self) -> bool:
        return bool(self.app_key and self.app_secret and self.access_token)

    def status(self) -> dict:
        try:
            read_apis = json.loads(settings.ALI1688_READ_APIS or "{}")
            if not isinstance(read_apis, dict):
                read_apis = {}
        except Exception:
            read_apis = {}
        return {
            "configured": self.configured,
            "mode": settings.ALI1688_MODE,
            "app_key": _mask(self.app_key),
            "app_secret_present": bool(self.app_secret),
            "access_token_present": bool(self.access_token),
            "refresh_token_present": bool(settings.ALI1688_REFRESH_TOKEN),
            "api_base": self.base,
            "search_api": self.search_api,
            "detail_api": self.detail_api,
            "read_apis": read_apis,
            "capabilities": {
                "product_search": True,
                "product_detail": True,
                "product_detail_available": bool(self.configured and settings.ALI1688_DETAIL_AVAILABLE),
                "product_detail_reason": (
                    None if (self.configured and settings.ALI1688_DETAIL_AVAILABLE)
                    else "当前应用没有 alibaba.fenxiao.productInfo.get 的 ACL；先申请/订购再设 ALI1688_DETAIL_AVAILABLE=1"
                ),
                "orders": bool(read_apis.get("orders")),
                "order_detail": bool(read_apis.get("order")),
                "logistics": bool(read_apis.get("logistics")),
                "refund": bool(read_apis.get("refund")),
                "favorites": False,
            },
            "boundary": "只读买家侧：不下单、不付款、不改价、不退款、不改地址",
        }

    def _require(self) -> None:
        if not self.configured:
            raise AppError(
                "1688 开放平台未配置",
                "在 .env 填 ALI1688_APP_KEY / ALI1688_APP_SECRET / ALI1688_ACCESS_TOKEN；"
                "没有凭证时选品台不会编候选，只显示「未配置」",
                code="E_SRC_UNAVAILABLE",
            )

    def call(self, api_path: str, params: dict[str, Any] | None = None, *, method: str = "GET") -> dict:
        """调用一个已开通的只读 API。

        api_path 形如 `param2/1/com.alibaba.product/alibaba.product.get`；
        也可以直接填配置里的完整 path（末尾已带 appKey）。
        """
        self._require()
        import requests

        params = dict(params or {})
        params.setdefault("access_token", self.access_token)
        path = api_path
        if not path.startswith("param2/"):
            path = f"param2/1/{path}"
        if not path.rstrip("/").endswith(self.app_key):
            path = f"{path.rstrip('/')}/{self.app_key}"
        encoded = {key: _param_value(value) for key, value in params.items() if value is not None}
        encoded["_aop_signature"] = sign(encoded, self.app_secret, url_path=path)
        url = f"{self.base}/{path}"
        try:
            if method.upper() == "POST":
                resp = requests.post(url, data=encoded, timeout=self.timeout)
            else:
                resp = requests.get(url, params=encoded, timeout=self.timeout)
        except Exception as exc:  # noqa: BLE001
            raise AppError(
                f"连不上 1688 开放平台：{type(exc).__name__}",
                "检查网络/代理；开放平台域名 gw.open.1688.com 需要能直连",
                code="E_SRC_NETWORK",
            ) from exc
        try:
            body = resp.json()
        except Exception:
            body = None
        if resp.status_code != 200:
            message = "1688 接口返回失败"
            error_code = "—"
            request_id = "—"
            if isinstance(body, dict):
                message = str(body.get("error_message") or body.get("message") or body.get("error") or message)
                error_code = str(body.get("error_code") or error_code)
                request_id = str(body.get("request_id") or request_id)
            hint = "检查 access_token 是否过期、应用是否已开通该接口、签名密钥是否匹配；不要盲目重试"
            if error_code == "gw.APIACLDecline":
                hint = "这个接口不在当前应用的 ACL 权限里；先在开放平台「能力管理」申请/订购，或改用已开通的搜索接口"
            elif error_code == "gw.SignatureInvalid":
                hint = "签名不匹配：核对 AppSecret；签名串必须是 urlPath + 排序后的参数"
            raise AppError(
                f"1688 返回 HTTP {resp.status_code}：{message}",
                f"{hint}。错误码 {error_code}，request_id {request_id}",
                code="E_SRC_HTTP",
            )
        if body is None:
            raise AppError(
                "1688 返回的不是 JSON",
                "先看响应前 200 字确认是 HTML 还是错误页；不要当成商品数据",
                code="E_SRC_BAD_JSON",
            )
        if "error" in body or "error_message" in body or body.get("success") is False:
            raise AppError(
                str(body.get("error_message") or body.get("message") or body.get("error") or "1688 接口返回失败"),
                f"检查接口权限与签名；错误码 {body.get('error_code', '—')}",
                code="E_SRC_API",
            )
        result = body.get("result")
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except Exception:
                pass
        return {"ok": True, "data": result, "raw": body}

    # ---- 关键词搜索（真实选品入口；只读）----
    def search_products(
        self,
        keyword: str,
        *,
        page: int = 1,
        page_size: int = 20,
        price_min: float | None = None,
        price_max: float | None = None,
        category_ids: list[str] | None = None,
        filters: list[str] | None = None,
    ) -> dict:
        keyword = (keyword or "").strip()
        if not keyword:
            raise AppError("搜索关键词为空", "输入关键词，如：折叠椅 / 收纳盒", code="E_SRC_PARAM")
        page = max(1, int(page or 1))
        page_size = max(1, min(int(page_size or 20), 50))
        # 国内分销词搜的入参是 FenXiaoKeyWordSearchParam：
        # 顶层字段必须放在 param 对象里，不能像普通 OpenAPI 一样平铺。
        param: dict[str, Any] = {
            "keywords": keyword,
            "pageNum": str(page),
            "pageSize": str(page_size),
        }
        if price_min is not None:
            param["priceStart"] = f"{float(price_min):.2f}"
        if price_max is not None:
            param["priceEnd"] = f"{float(price_max):.2f}"
        if category_ids:
            param["categoryIds"] = list(dict.fromkeys(_path_list(category_ids)))
        if filters:
            param["filter"] = list(dict.fromkeys(_path_list(filters)))
        params: dict[str, Any] = {"param": param}
        result = self.call(self.search_api, params, method="POST")
        items = _find_result(result["raw"]) or []
        rows = [normalize_search_item(item) for item in items if isinstance(item, dict)]
        # 「国内分销词搜」的总数不在顶层，而在 result.pageInfo.totalRecords。
        # 只读当前页条数会把「本页 24 条」误当成「总共 24 条」，分页也被关掉。
        page_info = result["data"].get("pageInfo") if isinstance(result["data"], dict) else None
        total = _int(_first(page_info or {}, "totalRecords", "total", "totalCount"))
        if total is None:
            total = _int(_first(result["raw"], "total", "totalResults", "totalCount", "recordCount"))
        if total is None:
            total = _int(_first(result["data"], "total", "totalResults", "totalCount", "recordCount"))
        if total is None:
            total = len(rows)
        return {
            "keyword": keyword,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": total > page * page_size if total is not None else len(rows) >= page_size,
            "items": rows,
            "api": self.search_api,
            "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }

    def get_product_detail(self, offer_id: str) -> dict:
        offer_id = str(offer_id or "").strip()
        if not offer_id:
            raise AppError("缺少 offer_id", "从搜索结果里选一个商品", code="E_SRC_PARAM")
        result = self.call(self.detail_api, {"offerId": offer_id}, method="POST")
        detail = normalize_detail(result["raw"])
        detail["offer_id"] = detail.get("offer_id") or offer_id
        detail["api"] = self.detail_api
        return detail

    def get_product(self, offer_id: str) -> dict:
        """兼容旧调用：商品详情。"""
        return self.get_product_detail(offer_id)

    # ---- 买家侧四个只读入口（按账号实际开通的映射调用）----
    def read_buyer(self, role: str, params: dict | None = None) -> dict:
        try:
            mapping = json.loads(settings.ALI1688_READ_APIS or "{}")
        except Exception:
            mapping = {}
        path = mapping.get(role) if isinstance(mapping, dict) else None
        if not path:
            raise AppError(
                f"1688 买家接口「{role}」未配置映射",
                "在 .env 的 ALI1688_READ_APIS 填 {\"orders\":\"param2/1/com.alibaba.trade/...\"}；"
                "不同账号开通的 API 不同，不拿猜测的接口名硬调",
                code="E_SRC_API_MAPPING",
            )
        return self.call(path, params or {})


client = Ali1688OpenAPI()
