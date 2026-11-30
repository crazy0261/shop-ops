"""1688 适配器：链接/商品ID、关键词快照、收藏夹、离线快照四个入口共用。

模式：
- fixture：读结构化快照（离线样例，页面标注"非实时抓取"），支持链接批量、
  收藏夹 offer_id 去重、关键词过滤、单条/批量。
- live：requests 直取 detail.1688.com；被反爬/要登录时抛 E_SRC_UNAVAILABLE，
  明确提示改用离线样例或补 cookie，绝不编造字段。
- snapshot：关键词快照模式，返回本次采集时间 + 候选清单。

图片只为远程 URL 或本地快照路径，落盘由导入服务统一做。
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from config import settings
from modules.m1_sourcing.adapters.base import (
    BaseAdapter,
    RawImage,
    RawProduct,
    SourcingError,
    SourcingUnavailable,
    clean,
    decimal_str,
    dims_mm,
    int_or_none,
    price_ladder as parse_price_ladder,
    weight_g,
)

OFFER_ID_RE = re.compile(r"(?:offer/)?(\d{5,20})(?:\.html)?")
ALICDN_IMG_RE = re.compile(r"(?:https?:)?//cbu01\.alicdn\.com/[^\s\"'\\<>]+?\.(?:jpg|jpeg|png|webp)", re.I)
PRICE_RE = re.compile(r'"(?:price|priceRange|beginAmountPrice)"\s*:\s*"([0-9.,\-]+)"')
SUBJECT_RE = re.compile(r'"subject"\s*:\s*"((?:[^"\\]|\\.)*)"')
OG_TITLE_RE = re.compile(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', re.I)
HTML_TITLE_RE = re.compile(r"<title>([^<]+)</title>", re.I)
TD_ATTR_RE = re.compile(r"<td[^>]*>\s*{label}\s*</td>\s*<td[^>]*>(.*?)</td>", re.I | re.S)
COMPANY_RE = re.compile(r'"companyName"\s*:\s*"((?:[^"\\]|\\.)*)"')
COMPANY_ID_RE = re.compile(r'"companyId"\s*:\s*"([0-9]+)"')


class Ali1688Adapter(BaseAdapter):
    name = "ali1688"
    label = "1688"
    source_type = "1688"
    capabilities = ("live_offer", "fixture", "link_batch", "keyword_snapshot", "favorites")
    note = "实时抓取需要网络与可用 cookie；被反爬时只报错，不用假数据填"
    fixture_file = "data/fixtures/ali1688_snapshot.json"

    # ------------------------------------------------------------ 入口

    def fetch(self, ref: Any) -> RawProduct:
        products = self.fetch_many(ref)
        if not products:
            raise SourcingError(
                "没有匹配的 1688 候选",
                "换一个关键词，或把模式切到「离线样例」先跑通链路",
                code="E_SRC_EMPTY",
            )
        return products[0]

    def fetch_many(self, ref: Any) -> list[RawProduct]:
        mode, offer_ids, fixture_path, keyword, limit = self._parse_batch_ref(ref)
        if keyword:
            products = self._fetch_fixture(None, fixture_path)
            needle = keyword.casefold()
            matched = [
                p for p in products
                if needle in str(p.title or "").casefold()
                or needle in str(p.category_path or "").casefold()
                or any(needle in str(v).casefold() for v in (p.attrs or {}).values())
            ]
            if limit:
                matched = matched[:limit]
            now = _now()
            for product in matched:
                product.source_mode = "snapshot"
                product.collected_at = now
                product.raw["keyword"] = keyword
                product.fields_source["keyword"] = "snapshot"
            return matched
        if mode == "fixture":
            products = self._fetch_fixture(offer_ids, fixture_path)
            return products[:limit] if limit else products
        products = [self._fetch_live(offer_id) for offer_id in offer_ids]
        return products[:limit] if limit else products

    def search_by_image(self, path: str) -> dict:
        target = Path(str(path or "")).expanduser()
        reason = (
            "1688 图搜需要开放平台 appkey + 图片上传权限；当前未配置，按契约返回空列表，不造候选。"
            "拿到权限后在此适配器里实现 search_by_image() 即可。"
        )
        return {
            "available": False,
            "candidates": [],
            "reason": reason,
            "requested_path": str(target),
            "path_exists": target.exists() if path else False,
        }

    # ------------------------------------------------------------ ref 解析

    def _parse_batch_ref(self, ref: Any) -> tuple[str, list[str], str | None, str | None, int | None]:
        """返回 (mode, offer_ids, fixture_path, keyword, limit)。"""
        if isinstance(ref, dict):
            raw_mode = str(ref.get("mode") or "").lower()
            fixture_path = clean(ref.get("fixture_file") or ref.get("path"))
            keyword = clean(ref.get("keyword") or ref.get("q"))
            limit = int_or_none(ref.get("limit"))
            if keyword:
                return ("fixture", [], fixture_path, keyword, limit)
            raw_items = ref.get("urls") or ref.get("links") or ref.get("offer_ids") or ref.get("favorites") or ref.get("ref")
            if raw_items is None:
                mode = "fixture" if raw_mode in {"fixture", "demo", "sample", "snapshot"} or not raw_mode else "live"
                return (mode, [], fixture_path, None, limit)
            if isinstance(raw_items, (str, int)):
                raw_items = [raw_items]
            ids = self._extract_ids(raw_items)
            mode = "fixture" if raw_mode in {"fixture", "demo", "sample", "snapshot"} else "live"
            if not ids:
                raise SourcingError(
                    "认不出 1688 链接/商品 ID",
                    "粘贴形如 https://detail.1688.com/offer/123456789.html 的链接，或直接给 5~20 位商品 ID",
                    code="E_SRC_REF",
                )
            return (mode, ids, fixture_path, None, limit)

        text = clean(ref)
        if text is None:
            return ("fixture", [], None, None, None)
        if text.lower() in {"fixture", "demo", "sample", "离线样例"}:
            return ("fixture", [], None, None, None)
        if text.lower().startswith("fixture:"):
            return ("fixture", [clean(text.split(":", 1)[1])], None, None, None)
        ids = self._extract_ids([text])
        if not ids:
            raise SourcingError(
                f"认不出 1688 链接/商品 ID：{text}",
                "粘贴形如 https://detail.1688.com/offer/123456789.html 的链接，或直接给 5~20 位商品 ID",
                code="E_SRC_REF",
            )
        return ("live", ids, None, None, None)

    def _extract_ids(self, raw_items: list[Any]) -> list[str]:
        ids: list[str] = []
        for item in raw_items:
            text = clean(item)
            if not text:
                continue
            for chunk in re.split(r"[\s,，;；、]+", str(text)):
                if not chunk:
                    continue
                match = OFFER_ID_RE.search(chunk)
                if not match:
                    continue
                offer_id = match.group(1)
                if offer_id not in ids:
                    ids.append(offer_id)
        return ids

    # ------------------------------------------------------------ 离线样例

    def _fixture_path(self, override: str | None = None) -> Path:
        if override:
            path = Path(override).expanduser()
            return path if path.is_absolute() else settings.ROOT / path
        return settings.ROOT / self.fixture_file

    def _fetch_fixture(self, offer_ids: list[str] | None, fixture_path: str | None = None) -> list[RawProduct]:
        path = self._fixture_path(fixture_path)
        if not path.exists():
            raise SourcingUnavailable(
                f"离线样例不存在：{path}",
                "先跑 python -m modules.m1_sourcing.fixtures --build 生成离线样例；或改用实时链接",
                code="E_SRC_FIXTURE_MISSING",
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SourcingUnavailable(f"离线样例不是合法 JSON：{path}", "重新生成一次夹具") from exc

        suppliers = {
            str(item.get("supplier_id")): item
            for item in (data.get("suppliers") or [])
            if item.get("supplier_id")
        }
        items = data.get("items") or []
        if offer_ids:
            wanted = {str(item) for item in offer_ids}
            items = [item for item in items if str(item.get("offer_id")) in wanted]
        products = [self._fixture_item_to_raw(item, data, path.parent, suppliers) for item in items]
        return [p for p in products if p.title or p.source_ref]

    def _fixture_item_to_raw(self, item: dict, root: dict, base_dir: Path, suppliers: dict) -> RawProduct:
        images: list[RawImage] = []
        for rel in (item.get("images") or [])[:6]:
            candidate = Path(rel)
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            if candidate.exists():
                images.append(RawImage(
                    path=str(candidate),
                    origin="generated",
                    license_note=root.get("license_note") or "离线样例素材，仅本地演示",
                ))
        attrs = {k: clean(v) for k, v in (item.get("attrs") or {}).items() if clean(v)}
        confidence = float(root.get("attr_confidence", 0.85))
        supplier_id = clean(item.get("supplier_id"))
        supplier_raw = item.get("supplier") or suppliers.get(str(supplier_id)) or {}
        supplier = {
            "supplier_id": supplier_id,
            "shop_name": clean(supplier_raw.get("shop_name") or supplier_raw.get("name") or item.get("supplier_name")),
            "shop_url": clean(supplier_raw.get("shop_url")),
            "location": clean(supplier_raw.get("location")),
            "rating": supplier_raw.get("rating"),
            "repeat_rate": supplier_raw.get("repeat_rate"),
            "ship_48h": supplier_raw.get("ship_48h"),
            "dropship": supplier_raw.get("dropship"),
            "cross_border": supplier_raw.get("cross_border"),
            "source_mode": root.get("source_mode") or supplier_raw.get("source_mode") or "fixture",
        }
        supplier = {k: v for k, v in supplier.items() if v not in (None, "")}
        ladder = parse_price_ladder(item.get("price_ladder"))
        if not ladder:
            ladder = parse_price_ladder(item.get("price_range"))
        product = RawProduct(
            source_type="1688",
            source_ref=str(item.get("offer_id")),
            title=clean(item.get("title")),
            title_en=clean(item.get("title_en")),
            detail_url=clean(item.get("detail_url")) or f"https://detail.1688.com/offer/{item.get('offer_id')}.html",
            category_path=clean(item.get("category_path")),
            category_id=clean(item.get("category_id")),
            cost_cny=decimal_str(item.get("price")),
            weight_g=weight_g(item.get("weight")),
            dims=dims_mm(item.get("dims"), "cm"),
            attrs=attrs,
            attr_confidence={k: confidence for k in attrs},
            images=images,
            skus=item.get("skus") or [],
            variants=item.get("variants") or item.get("skus") or [],
            shipping_from=clean(item.get("shipping_from")),
            supplier_id=supplier_id,
            supplier_name=clean(item.get("supplier_name") or supplier.get("shop_name")),
            supplier=supplier,
            price_ladder=ladder,
            price_min=decimal_str(item.get("price_min")),
            price_max=decimal_str(item.get("price_max")),
            moq=int_or_none(item.get("moq")),
            stock=int_or_none(item.get("stock")),
            stock_json=item.get("stock_json") or {},
            freight=item.get("freight") or {},
            packaging=clean(item.get("packaging")),
            pack_qty=int_or_none(item.get("pack_qty")),
            video_url=clean(item.get("video_url")),
            price_note=clean(item.get("price_note")),
            source_mode=str(item.get("source_mode") or root.get("source_mode") or "fixture"),
            collected_at=clean(item.get("collected_at")) or clean(root.get("captured_at")),
            fields_source={key: "fixture" for key in (
                "title", "price_ladder", "moq", "stock", "supplier", "freight", "weight_g", "dims"
            )},
            raw={"offer_id": item.get("offer_id"), "source_mode": item.get("source_mode") or "fixture"},
            adapter_note=root.get("note") or "离线样例（非实时抓取）",
        )
        return product.finalize()

    # ------------------------------------------------------------ 实时抓取

    def _fetch_live(self, offer_id: str | None) -> RawProduct:
        if not offer_id:
            raise SourcingError(
                "实时模式需要 offer id",
                "粘贴完整 1688 链接，或把模式切到「离线样例」先跑通链路",
                code="E_SRC_REF",
            )
        url = f"https://detail.1688.com/offer/{offer_id}.html"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            ),
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        try:
            resp = requests.get(url, headers=headers, timeout=20, allow_redirects=True)
        except requests.RequestException as exc:
            raise SourcingUnavailable(
                f"连不上 1688：{type(exc).__name__}",
                "检查网络/代理；或改用离线样例（fixture 模式）跑通导入链路",
                code="E_SRC_NETWORK",
            ) from exc

        body = resp.text or ""
        if resp.status_code in {401, 403, 412, 429} or "login.1688.com" in resp.url or "拦截" in body[:3000]:
            raise SourcingUnavailable(
                f"1688 拒绝抓取（HTTP {resp.status_code}）",
                "需要可用 cookie/登录态或开放平台接口；当前不绕过，也不编造数据。先用离线样例验收链路",
                code="E_SRC_BLOCKED",
            )

        title = self._extract_title(body)
        if not title:
            raise SourcingUnavailable(
                f"1688 页面没解析出商品标题（HTTP {resp.status_code}）",
                "页面结构可能变了或被降级；把页面另存后人工核对，不要用占位标题",
                code="E_SRC_PARSE",
            )
        price_range = self._extract_field(body, "priceRange")
        price = self._extract_price(body, price_range)
        ladder = parse_price_ladder(price_range) if price_range else []
        images = [RawImage(url=url, origin="1688", license_note="1688 供应商图，仅内部档案；上架前需授权确认")
                  for url in self._extract_images(body)[:6]]
        attrs = self._extract_attrs(body)
        if price_range:
            attrs["price_range"] = price_range
        moq = int_or_none(attrs.get("起订量") or attrs.get("起批量") or attrs.get("MOQ"))
        stock = int_or_none(attrs.get("库存") or attrs.get("可售库存"))
        supplier_name = self._extract_company(body)
        supplier_id = self._extract_company_id(body)
        product = RawProduct(
            source_type="1688",
            source_ref=offer_id,
            title=title,
            detail_url=url,
            cost_cny=price,
            weight_g=weight_g(attrs.get("重量") or attrs.get("毛重")),
            dims=dims_mm(attrs.get("尺寸") or attrs.get("长宽高"), "cm"),
            attrs=attrs,
            attr_confidence={k: 0.80 for k in attrs},
            images=images,
            shipping_from=clean(attrs.get("发货地") or attrs.get("产地")),
            supplier_id=supplier_id,
            supplier_name=supplier_name,
            supplier={"supplier_id": supplier_id, "shop_name": supplier_name, "source_mode": "live"},
            price_ladder=ladder,
            moq=moq,
            stock=stock,
            source_mode="live",
            collected_at=_now(),
            fields_source={key: "live" for key in ("title", "cost_cny", "images", "detail_url")},
            raw={"url": url, "status": resp.status_code},
            adapter_note="1688 实时页面解析；缺字段一律留空",
        )
        return product.finalize()

    def _extract_title(self, body: str) -> str | None:
        for regex in (SUBJECT_RE, OG_TITLE_RE, HTML_TITLE_RE):
            match = regex.search(body)
            if match:
                text = html.unescape(match.group(1)).strip()
                text = re.sub(r"\s*[-_]?\s*阿里巴巴.*$", "", text).strip()
                if text:
                    return text
        return None

    def _extract_field(self, body: str, key: str) -> str | None:
        match = re.search(rf'"{key}"\s*:\s*"([^"]+)"', body)
        return clean(html.unescape(match.group(1))) if match else None

    def _extract_price(self, body: str, price_range: str | None) -> str | None:
        if price_range:
            value = decimal_str(price_range)
            if value:
                return value
        match = PRICE_RE.search(body)
        return decimal_str(match.group(1)) if match else None

    def _extract_company(self, body: str) -> str | None:
        match = COMPANY_RE.search(body)
        return clean(html.unescape(match.group(1))) if match else None

    def _extract_company_id(self, body: str) -> str | None:
        match = COMPANY_ID_RE.search(body)
        return match.group(1) if match else None

    def _extract_images(self, body: str) -> list[str]:
        urls = []
        for match in ALICDN_IMG_RE.finditer(body):
            url = match.group(0)
            if url.startswith("//"):
                url = "https:" + url
            if url not in urls:
                urls.append(url)
        return urls

    def _extract_attrs(self, body: str) -> dict[str, str]:
        attrs: dict[str, str] = {}
        labels = ("材质", "颜色", "尺寸", "长宽高", "重量", "毛重", "产地", "发货地", "风格", "容量", "起订量", "起批量", "库存")
        for label in labels:
            match = TD_ATTR_RE.pattern.format(label=re.escape(label))
            hit = re.search(match, body, re.I | re.S)
            if hit:
                value = clean(re.sub(r"<[^>]+>", "", html.unescape(hit.group(1))))
                if value:
                    attrs[label] = value
        return attrs


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
