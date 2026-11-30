# TikTok 商城商品一键导入商品档案

> 入口：商品档案页 ›「从 TikTok 商城导入」。（2026-11-26）

## 一句话

把 TikTok 商城商品详情链接粘进弹窗，**读取公开商品页 → 预览字段来源 → 一键建档**：标题、描述、图片、SKU/价格/库存、店铺与评价按页面原值写进本地商品档案；页面没给的成本、重量、尺寸、内部类目**留空标「待补」**，不估算、不补行业均值。

## 为什么不用官方 API

TikTok Shop Partner API 需要 App Key/Secret + 店铺授权（`.env` 里目前没有任何 TTS 凭证）。这条链路只用**公开 PDP 的 HTML**：页面里本来就带 `__MODERN_ROUTER_DATA__`（商品块 `page_config.components_map[*].component_data.product_info`），字段齐全，不需要登录、不调用私有接口、不产生费用。

`/api/v1/m2/*`、`/health` 都不用改；新模块 `app/modules/m13_tts_import/` 由 `server.py` 自动挂载。

## 取数链路

```
粘贴链接
  → parse_url        只认 https://shop.tiktok.com/<地区>/pdp/<标题>-<商品ID>
  → fetch_html       UA 伪装成普通浏览器，25s 超时，失败重试 1 次
  → extract_router   <script id="__MODERN_ROUTER_DATA__"> → JSON
  → build_draft      字段/图片/SKU/价格/店铺 + 每个字段带 JSON 路径证据
  → 预览（不落库、不下载图）
  → commit           写 products / product_fields / product_images / product_variants / media_assets
```

## 字段映射

| 档案字段 | 来源（JSON 路径） | 说明 |
|---|---|---|
| 标题 `title` / 英文标题 `title_en` | `.title` | 页面原文，不翻译、不改写 |
| 描述 `description` | `.desc_blocks[type=text]` | 只拼文字块；图片块另存为详情图 |
| 类目路径 `category_path` | 面包屑组件 `bread_crumbs` | 如 Home Supplies > Home Decor > Candle Holders |
| TikTok 类目 `tiktok_category_id` | `.categories[is_leaf]` | 叶子类目 ID + 名称进 `tiktok_category` |
| 售价 `price_min` / `price_max` | `.price.min_sku_price` / `max_sku_price` | 保留两位小数字符串 |
| 原价 `price_origin_min` / 币种 `currency` | `.price.*` | — |
| 销量 / 评分 / 评论数 | `.sold_count` / `.review.*` | 页面口径，标注为商城数据 |
| 店铺名 / ID / 评分 / 粉丝 | `.seller.*` | — |
| 配送方式 / 时效 / 包邮 / 运费 | `.logistic.*` | — |
| 材质、颜色、风格、特点、表面工艺、主题、电压、功率、容量、品牌 | `.specifications` 同名规格 | 只映射白名单，其余规格进 `attributes_json` |
| SKU 变体 | `.skus[*].sku_sale_props` | 变体名「Color: Amber flower shape」；`merchant_sku` = TikTok `sku_id`；库存、现价照原值（0 库存保留 0） |
| 主图 + 角度图 + 详情长图 | `.images[*]`、`.desc_blocks[type=image]` | 全部下载落 `data/uploads/<商品ID>/`，按 pHash 同图只留一份 |
| 重量 / 尺寸 | `.specifications` 里的 Weight / Dimensions | **有明确单位才解析**（kg/g/oz/lb、mm/cm/in）；没有就空着 |

## 明确不写、留给人工的

- **采购成本 `cost_cny`**：商城售价不是成本，不拿零售价倒推。
- **重量 / 长宽高**：页面规格里没有就不填，不用类目均值猜。
- **内部类目 `category_id`**：TikTok 叶子类目只写进 `tiktok_category_id`，映射到自己的类目模板要人工确认。
- **品牌**：页面规格里没有 Brand 就留空，不把店铺名当品牌。
- **颜色**：这个商品的规格表里没有 Color 字段（颜色只在 SKU 变体里），所以 `color` 标待补；SKU 里六种颜色原样保留。

## 数据口径

- 导入的档案 `source_type = tiktok_shop`、`source_ref = TikTok 商品 ID`、`is_test = 0`（真实页面数据，不冒充演示数据）。
- 每个字段一行 `product_fields`，带 `source = tiktok_pdp`、`confidence = 1.0`、`evidence`（页面地址 + JSON 路径 + 抓取时间），在商品档案的「字段证据」里可逐项回查。
- 版权：图片 `origin = tiktok`，`license_note = TikTok Shop 公开商品页；版权归原店铺，未获授权不得直接发布`。图只本地留档，不等于拿到发布授权。
- 每次导入在 `data/tts_import/<商品ID>_<时间>.json` 留一份解析快照，便于复核。
- 同一商品 ID 重复导入不建第二条，直接返回已有档案 ID（幂等）。

## 接口

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/v1/tts/preview` | `{"url": "..."}` → 草稿（字段/图片/SKU/缺项/是否已存在），不落库 |
| POST | `/api/v1/tts/import` | `{"url": "...", "download_images": true, "image_limit": 9, "detail_image_limit": 6}` → 建档 |

## 自测方法与验收口径

1. 找一条公开的 TikTok Shop PDP 链接（形如 `shop.tiktok.com/<区域>/pdp/<slug>/<商品ID>`）。
2. 粘贴到「从 TikTok 商城导入」，先预览字段来源，再一键建档。
3. 验收只看三件事：字段是否带 `source=tiktok_pdp` 证据、页面没给的字段是否写「待补」、同商品 ID 重复导入是否幂等。
4. 截图留档按你自己的路径保存，不要跟着分享包分发。

## 限制与风险

- 依赖 TikTok 页面结构：改版后 `__MODERN_ROUTER_DATA__` / `component_data.product_info` 可能变形，届时解析报「页面结构变了」，不会返回半真半假的档案。
- 地区与网络：页面有风控（`risk_level` 字段真实存在），本机代理不稳时会抓不到；失败会明确报错，可重试。
- 只读公开页：登录后才可见的价格、优惠券、达人佣金拿不到。
- 图片是 CDN 外链一次性下载，链接过期就落不下来；单张失败只记 warning，不影响建档。
