# PRD｜TikTok 商城商品一键导入商品档案

| 项目 | 内容 |
|---|---|
| 版本 | v1.1（2026-11-29）｜v1.0 → v1.1：按官方文档补齐类目资产接口、10 项凭证、签名三坑与错误码 |
| 日期 | 2026-11-29 |
| 状态 | 待评审（后端骨架已实现，端到端未跑通） |
| 关联文档 | `docs/TikTok商城一键导入商品档案.md`（实现说明）、`docs/PRD-电商工作台-平台版-v2.md` §9（平台侧接口详规）、`docs/电商工作台粗略方案.md` |
| 代码位置 | `app/modules/m13_tts_import/`、`app/web/pages/商品档案.js`、`scripts/tts_callback.py`、`scripts/tts_selfcheck.py` |
| 验收口径 | 以本文档「11. 验收矩阵」逐条判定，不以"代码写完了"判定 |
| **接口口径** | **以 TikTok Shop 官方文档为唯一权威**（`partner.tiktokshop.com/docv2/...`）。本文与官方文档冲突时以官方为准，并回头修本文与代码 |

---

## 1. 背景与要解决的问题

运营在 TikTok 商城看到合适的商品，想把标题、图片、SKU、价格搬进本地商品档案，避免手工复制。现状有三个硬事实：

| 事实 | 证据（2026-11-29 实测） |
|---|---|
| 消费站 `shop.tiktok.com` 在本机不可达 | 直连超时；走代理 `CONNECT` 后 TLS 被断；`POST /tts/preview` 返回 `E_TTS_FETCH ProxyError`，20.4s 失败 |
| 开放平台 `open-api.tiktokglobalshop.com` 可达 | 签名正确时稳定返回真实业务码（`36009004` / `36009005`），说明请求结构被接受 |
| 开放平台每个请求都必须带 `x-tts-access-token` | 不带 → `36009004`；带错误值 → `36009005`；官方文档对 `category_assets` 也标注 `accessToken`，**无任何免令牌的读接口** |

**结论：想拿到数据，只有「官方 Open API + 店铺授权」这一条路。**

## 2. 目标与非目标

**目标**

1. 把一件 TikTok 商城商品 1:1 搬进本地档案：标题、描述、图片、SKU/价格/库存、类目、店铺信息。
2. 每个字段可回溯来源（哪条 URL、哪个 JSON 路径、什么时候抓的）。
3. 页面没给的字段（采购成本、内部类目等）**留空标「待补」，不估算、不倒推**。
4. 同一商品重复导入不产生第二条档案（幂等）。

**非目标（本期不做）**

- 不做商品编辑后回写 TikTok；只读。
- 不做批量/定时抓取；本期一次一件。
- 不做图片二次加工（抠图、去水印）——那是 m4_image 的职责。
- 不猜采购成本：零售价 ≠ 成本，绝不倒推。

## 3. 用户与场景

| 角色 | 场景 | 期望 |
|---|---|---|
| 选品运营 | 在商品档案页点「从 TikTok 商城导入」，选店铺 → 选商品 → 看草稿 → 建档 | 30 秒内拿到一份可直接用的档案 |
| 选品运营 | 导入后看「字段证据」 | 能指着一个价格说"这是从哪个字段来的" |
| 开发/运维 | 凭证过期 | 明确报 `105004` 并给续期命令，不静默失败 |

## 4. 名词表（业务语言，不是实现细节）

| 术语 | 定义 | 易混点 |
|---|---|---|
| **店铺通道** | 通过官方 Open API 读取店铺商品 | 需要授权，数据最全 |
| **链接通道** | 粘贴商品详情页 URL，读公开 HTML | 不需要授权，但本机网络不通 |
| **店铺授权** | 商家在 TikTok 侧允许本应用读取其店铺数据的一次性动作 | 授权完成 ≠ 拿到凭证，见下 |
| **授权码 auth_code** | 授权完成瞬间由 TikTok 拼在**回调地址**上返回的临时码，10 分钟有效、只能用一次 | 它就是换 token 的唯一凭据，丢了只能重新授权 |
| **access_token** | 调 Open API 的令牌，放请求头 `x-tts-access-token` | 有有效期，过期用 `refresh_token` 续 |
| **shop_cipher** | 接口里代表"哪个店铺"的加密串 | **不是 shop_id**，两者不可互换；`/authorization/202309/shops` 会返回它 |
| **草稿 draft** | 归一化后的商品数据，含字段、图片、SKU、缺项、证据 | 草稿不落库 |
| **建档 commit** | 把草稿写进 5 张表并下载图片 | 幂等，重复调用返回已有档案 |
| **待补** | 必填但来源没给的字段 | 是"缺"，不是"空值可以随便填" |
| **字段证据** | 每个字段的来源 URL + JSON 路径 + 抓取时间 | 存在 `product_fields.evidence` |

## 5. 业务流程图

```mermaid
flowchart TB
    subgraph U["用户操作（商品档案页）"]
        A1["点击 从 TikTok 商城导入"] --> A2{"选择通道"}
        A2 -->|"店铺通道（推荐）"| A3["选店铺 → 浏览商品列表"]
        A2 -->|"链接通道"| A4["粘贴商品详情页链接"]
    end

    subgraph S["服务端 m13_tts_import"]
        A3 --> B1["GET /api/v1/tts/shop/products"]
        B1 --> B2["POST /api/v1/tts/shop/preview"]
        A4 --> C1["POST /api/v1/tts/preview"]
        B2 --> D["生成草稿：字段 + 证据 + 缺项 + 图片 + SKU"]
        C1 --> D
        D --> E{"人工确认"}
        E -->|"要改 / 放弃"| A1
        E -->|"确认建档"| F["POST /tts/shop/import 或 /tts/import"]
        F --> G["importer.commit：事务写 5 表 + 下载图片 + 存快照"]
        G --> H["跳转商品详情页"]
    end

    subgraph X["外部依赖"]
        B1 -.-> X1["TikTok Open API 商品搜索"]
        B2 -.-> X1
        F -.-> X1
        C1 ==> X2["shop.tiktok.com 商品页（本机不可达）"]
        G -.-> X3["TikTok CDN 图片"]
    end

    subgraph ERR["异常分支"]
        E1["缺凭证 → E_TTS_CRED"]
        E2["token 过期 → 105004"]
        E3["页面结构变了 → E_TTS_PARSE"]
        E4["图片下载失败 → warning，不阻断建档"]
    end

    B1 -.-> E1
    B2 -.-> E2
    C1 -.-> E3
    G -.-> E4
```

## 6. 业务分层图

```mermaid
flowchart TB
    subgraph L1["① 接入层 Interface"]
        W1["商品档案页 · 导入弹窗"]
        W2["REST /api/v1/tts/* · Flask Blueprint"]
        W3["CLI：tts_oauth.py 授权 / tts_selfcheck.py 自检"]
    end

    subgraph L2["② 应用层 Application（编排）"]
        S1["preview 用例：取数 → 生成草稿 → 查重 → 返回"]
        S2["import 用例：取数 → 生成草稿 → commit → 返回档案 ID"]
    end

    subgraph L3["③ 领域层 Domain"]
        D1["openapi.build_draft：官方商品对象 → 草稿"]
        D2["pdp.build_draft：页面路由数据 → 草稿"]
        D3["templates：按类目取必填项 → 缺项清单"]
        D4["importer：幂等判定 / 字段证据 / 变体 / 快照"]
    end

    subgraph L4["④ 基础设施 Infrastructure"]
        I1["core.db · SQLite 事务"]
        I2["m2_product.media · 图片落盘 + pHash 去重"]
        I3["core.workspace · 工作区隔离"]
        I4["config.settings · .env 凭证"]
        I5["core.events · 导入事件"]
    end

    subgraph L5["⑤ 外部系统 External"]
        E1["TikTok Shop Open API"]
        E2["TikTok 授权服务 auth.tiktok-shops.com"]
        E3["shop.tiktok.com + 图片 CDN"]
    end

    W1 --> W2
    W3 --> E2
    W2 --> S1
    W2 --> S2
    S1 --> D1
    S1 --> D2
    S1 --> D3
    S2 --> D4
    D4 --> I1
    D4 --> I2
    D1 --> E1
    D2 --> E3
    I1 --> I3
    S2 --> I4
    D4 --> I5
```

## 7. 功能需求

| 编号 | 需求 | 规则 | 验收标准 |
|---|---|---|---|
| FR-01 | 通道选择 | 两通道共用同一套建档逻辑，仅在"取数"环节分叉 | 同一件商品走任一通道，落库结构一致 |
| FR-02 | 店铺列表 | 展示已授权店铺的名称、地区、店铺 ID | 能选到店铺；`cipher` 不展示明文 |
| FR-03 | 商品列表 | 分页拉取店铺商品，展示标题、状态、SKU 数、主图 | 翻页不重复、不丢页 |
| FR-04 | 预览 | 返回字段、图片、SKU、缺项、是否已存在；**不落库、不下载图** | 预览后 `products` 行数不变 |
| FR-05 | 建档 | 一件商品一条 `products`，`source_type=tiktok_shop`，`source_ref=商品ID`，`is_test=0` | 库里有且仅有一条 |
| FR-06 | 幂等 | 同商品重复导入返回已有档案 ID 与提示语 | 第二次调用 `already=true`，行数不变 |
| FR-07 | 字段证据 | 每字段一行 `product_fields`，带 `source`、`confidence=1.0`、`evidence`（URL+JSON 路径+时间） | 详情页能逐项回查 |
| FR-08 | 缺项标注 | 按类目模板算必填缺项，返回中文标签，**不写假值** | 缺项出现在 `missing_labels`，且对应字段不落库 |
| FR-09 | 图片 | 主图 + 详情图下载到本地，`origin=tiktok`，同图只留一份 | 落盘数 = 去重后数；失败只记 warning |
| FR-10 | 快照 | 每次建档在 `data/tts_import/<商品ID>_<时间>.json` 留一份解析结果 | 文件存在且内容为完整草稿 |
| FR-11 | 凭证状态 | `/tts/status` 如实反映两条通道可用性 | 不可用时 `ready=false`（**当前缺陷，见 12.1**） |
| FR-12 | 错误可诊断 | 每类失败给业务码 + 人话 + 下一步动作 | 见第 9 节错误码表 |

## 8. 需要对接的 API 清单

### 8.1 外部 · 授权与令牌（基址 `https://auth.tiktok-shops.com`）

| # | 用途 | 方法 | 路径 | 鉴权方式 | 参数 | 返回关键字段 |
|---|---|---|---|---|---|---|
| A1 | 授权码换令牌 | GET | `/api/v2/token/get` | `app_key` + `app_secret` 明文放 query（此接口不签名） | `app_key`、`app_secret`、`auth_code`、`grant_type=authorized_code` | `access_token`、`access_token_expire_in`、`refresh_token`、`refresh_token_expire_in`、`seller_name`、`granted_scopes` |
| A2 | 令牌续期 | GET | `/api/v2/token/refresh` | 同上 | `app_key`、`app_secret`、`refresh_token`、`grant_type=refresh_token` | 同 A1 |

**授权入口（人工一步，不可省略）**

```
https://services.tiktokshop.com/open/authorize?service_id=7712398811005421318
```

商家登录后点「授权」，浏览器 302 跳回回调地址 `?code=<auth_code>&state=...`。**三个硬约束**：

1. `code` 只在这一次跳转里出现，**没有补领接口**；
2. 约 **10 分钟**失效，且**只能用一次**（换过即废）；
3. Partner Center 登记的回调必须与 `TTS_REDIRECT_URI` **逐字一致**——本项目为 `http://localhost:8080/callback`（含端口、无尾斜杠）。

所以「先点授权、后开接收器」等于白点一次；正确顺序是**接收器先在线，再点授权**。

### 8.2 外部 · 业务接口（基址 `https://open-api.tiktokglobalshop.com`）

所有请求都要：`app_key`、`timestamp`（秒）、`sign`（签名，见 8.3）；令牌走请求头 `x-tts-access-token`。

| # | 用途 | 方法 | 路径 | 额外必传 | 可选 | 返回关键字段 | 备注 |
|---|---|---|---|---|---|---|---|
| B1 | 已授权店铺 | GET | `/authorization/202309/shops` | — | `page_size`、`page_token` | `data.shops[].{id,name,region,cipher}` | **不能带 `shop_cipher`**，带了报 `36009004` |
| B2 | 商品列表 | POST | `/product/202309/products/search` | `shop_cipher` | `page_size`（1–100）、`page_token`、body.`status` | `data.products[]`、`data.next_page_token` | **必须 POST**；翻页只认 `next_page_token`，无 offset |
| B3 | 商品详情 | GET | `/product/202309/products/{product_id}` | `shop_cipher` | — | 单个商品对象（含 `skus`、`main_images`、`package_weight`、`package_dimensions`、`category_chains`） | 建档取数走这个 |
| B4 | **已授权类目资产** | GET | `/authorization/202405/category_assets` | — | 无 | `data.category_assets[].{cipher,target_market,category{id,name}}` | 官方口径：**需要 accessToken**；不带 `shop_cipher`；见 8.2.1 |

**请求头**

| Header | 值 | 说明 |
|---|---|---|
| `x-tts-access-token` | 令牌 | 不进 query，**不参与签名** |
| `Content-Type` | `application/json` | POST 必带 |

#### 8.2.1 B4 类目资产：官方定义与用途边界

官方原文（`partner.tiktokshop.com/docv2/page/get-authorized-category-assets-202405`）：

> Retrieves the list of business category assets authorized by a partner for an app. … and obtain the corresponding category asset cipher for use as an **input parameter in affiliate partner related APIs**.

按官方口径落成四条结论：

| 项 | 官方口径 | 对本项目的影响 |
|---|---|---|
| 鉴权 | `accessToken`（即 `x-tts-access-token`） | 缺 token 时**不能**调，别指望它是免令牌探活接口 |
| 参数 | 无 query、无 body | 不需要 `shop_cipher`，也不需要类目 ID |
| 返回 | `cipher`（加密串，形如 `TTP_XF90ig...`，**不解密**）、`target_market`（如 `US`）、`category{id,name}` | `category` 是**业务类目**（官方示例 `id=3, name="Customer Support"`），**不是商品类目** |
| 用途 | 给 **affiliate partner** 系列接口传 `category_asset_cipher` | **与商品导入无关**。商品类目走 B3 的 `category_chains`，两者不可混用 |

**据此定一条硬规则**：`category_assets` 只做「授权体检 + 联盟侧备用」，**不参与**本功能的取数与建档；若将来做联盟选品，`cipher` 原样透传给 `category_asset_cipher`，不做解码、不做映射。

### 8.3 签名算法（v2，`openapi.sign()`）

1. 取全部 query 参数，剔除 `sign` 与 `access_token`；
2. 按 key 升序拼成 `{key}{value}`（是拼接，**不是** `key=value&`）；
3. 前缀请求 path（如 `/product/202309/products/search`）；
4. 非 multipart 时后缀 JSON body 字符串（紧凑、无空格；空 body 不拼）；
5. 前后各包一次 `app_secret`；
6. `HMAC-SHA256(key=app_secret)` → 小写十六进制。

**三个实测踩过的坑**

| 坑 | 报错 | 正确做法 |
|---|---|---|
| 给 `shops` / `category_assets` 传了 `shop_cipher` | `36009004` | 授权域接口一律不带 cipher |
| 用 GET 调商品搜索 | `36009010 Invalid method` | B2 必须 POST，且 body 参与签名 |
| 签名用的 body 与发出去的字节不一致 | `105002` | 同一份字符串签一次、发一次，不二次 `json.dumps` |

### 8.4 内部接口（`http://127.0.0.1:8790`）

| # | 方法 | 路径 | 入参 | 出参要点 | 落库 | 状态 |
|---|---|---|---|---|---|---|
| C1 | GET | `/api/v1/tts/status` | — | 两通道 `ready` / `missing` / `region` / `shop_id` / 令牌剩余有效期 | 否 | 已实现 |
| C2 | POST | `/api/v1/tts/preview` | `{url}` | 草稿 + `exists` | 否 | 已实现（**本机必失败**） |
| C3 | POST | `/api/v1/tts/import` | `{url, download_images, image_limit, detail_image_limit}` | `product_id`、`fields`、`variants`、`images`、`warnings` | 是 | 已实现（**本机必失败**） |
| C4 | GET | `/api/v1/tts/shop/shops` | — | 店铺列表（含 `cipher`） | 否 | 已实现，缺凭证时 `400 E_TTS_CRED` |
| C5 | GET | `/api/v1/tts/shop/products` | `page_size`、`page_token`、`status` | 商品列表 + `next_page_token` | 否 | 已实现，同上 |
| C6 | POST | `/api/v1/tts/shop/preview` | `{product_id}` | 草稿 + `exists` | 否 | 已实现，同上 |
| C7 | POST | `/api/v1/tts/shop/import` | `{product_id, download_images, image_limit, detail_image_limit}` | 建档结果 | 是 | 已实现，同上 |
| C8 | GET | `/api/v1/tts/shop/category-assets` | — | `category_assets[]`（`cipher` / `target_market` / `category`） | 否 | 已实现，**仅授权体检用**，见 8.2.1 |

响应统一包一层：`{"ok":true,"data":...,"meta":{...}}`；失败 `{"ok":false,"error":{"code","message","hint"}}`。

### 8.5 凭证与配置项（`.env`，权限 600）

**已确认的应用参数（唯一口径）**：Service ID `7712398811005421318`、App Key `6m1in9l5tbliq`、回调 `http://localhost:8080/callback`、默认站点 `MY`。App Secret 为 40 位，只存 `.env`，**不写进文档、不进日志**。

| 配置项 | 含义 | 从哪拿 | 缺失后果 | 现状 |
|---|---|---|---|---|
| `TTS_APP_KEY` | 应用 Key | Partner Center → App 详情 | 全链路不可用（`Invalid 'app_key'`） | ✅ 已配 |
| `TTS_APP_SECRET` | 应用 Secret | 同上 | 签名不过（`105002`） | ✅ 已配（v1.1 更新为新值） |
| `TTS_SERVICE_ID` | 服务商 ID | 授权地址里的 `service_id` | 授权页打不开 | ✅ 已配 |
| `TTS_REDIRECT_URI` | 回调地址 | 应用配置里登记 | 拿不到 `auth_code` | ✅ 已配 |
| `TTS_ACCESS_TOKEN` | 访问令牌 | A1 换取 | `36009004` / `E_TTS_CRED` | ❌ **缺** |
| `TTS_REFRESH_TOKEN` | 续期令牌 | A1 换取 | 过期后只能重新授权 | ❌ **缺** |
| `TTS_SHOP_CIPHER` | 店铺加密标识 | B1 返回 | 商品接口不可用（`105006` / `E_TTS_CRED`） | ❌ **缺** |
| `TTS_SHOP_ID` | 店铺数字 ID（仅展示/归档） | B1 返回 | 不影响调用 | ⚠️ 现为 Service ID，待覆盖 |
| `TTS_REGION` | 站点（US/MY/…） | B1 返回 | 币种/链接展示可能不准 | ⚠️ 现为 `MY` |
| `TTS_MODE` | `auto`/`sandbox`/`live` | 自填 | `auto` 在缺凭证时回落沙箱 | ✅ `auto` |
| `TTS_TIMEOUT` | 单请求超时（秒） | 自填，默认 25 | — | ✅ |
| `TTS_API_BASE` / `TTS_AUTH_BASE` | 接口基址 | 默认值即可 | — | ✅ 默认值 |

## 9. 错误码对照

| 来源 | 码 | 含义 | 处理动作 |
|---|---|---|---|
| TikTok | `36004004` | `auth_code` 无效（**实测**） | code 过期/已用/回调不一致 → 重新授权，一次一码 |
| TikTok | `36009004` | `x-tts-access-token` 无效/缺失（**实测**）；授权域接口误传 `shop_cipher` 也报它 | 补 `TTS_ACCESS_TOKEN`；授权域接口去掉 cipher |
| TikTok | `36009005` | `access_token` 无效（**实测**） | 同上 |
| TikTok | `105002` | 签名不通过 | 核对 `app_secret` 与参与签名的字段 |
| TikTok | `105004` | 令牌失效 | 用 A2 续期，或重走授权 |
| TikTok | `105005` | 应用无此接口权限 | Partner Center 勾 scope |
| TikTok | `105006` | `shop_cipher` 与令牌不匹配 | 用 B1 返回的 `cipher` |
| TikTok | `36009010` | 方法不对 | 商品搜索必须 POST |
| 本地 | `E_TTS_CRED` | 本地凭证不全 | 补 `.env` 并重启 |
| 本地 | `E_TTS_API_NET` | 到开放平台网络不通 | 查出口/代理；勿与商城站混淆 |
| 本地 | `E_TTS_API_BODY` | 返回不是 JSON | 多为网关拦截，看 HTTP 状态 |
| 本地 | `E_TTS_FETCH` | 抓不到商品页 | 换网络；本机当前必然出现 |
| 本地 | `E_TTS_PARSE` | 页面结构变了 | 按新结构补解析 |
| 本地 | `E_TTS_DRAFT` / `E_TTS_TITLE` | 草稿缺商品 ID / 标题 | 换链接或手填标题 |

## 10. 字段映射与落库规则

### 10.1 店铺通道（`source=tiktok_shop_api`）

| 草稿字段 | 来源（官方对象路径） | 说明 |
|---|---|---|
| `title` / `title_en` | `.name` | 原文，不翻译 |
| `description` | `.description` | 富文本原样 |
| `category_path` | `.category_chains[].local_name` | 用 `>` 连接 |
| `tiktok_category` / `category_leaf_id` | `.category_chains[is_leaf]` | 只写 TikTok 类目，不映射内部类目 |
| `price_min` / `price_max` / `currency` | `.skus[].price.tax_exclusive_price` / `.currency` | 保留两位小数字符串 |
| `weight_g` | `.package_weight{value,unit}` | 单位换算成 g；无单位则空 |
| `dims` | `.package_dimensions{length,width,height,unit}` | 换算成 mm |
| `skus` | `.skus[]` + `.sales_attributes` | 变体名形如 `Color: Gray`；库存 0 保留 0 |
| `shop_name` / `shop_id` | `.shop.name` / `.shop.id` | — |

### 10.2 链接通道（`source=tiktok_pdp`）

标题/描述/面包屑/叶子类目/价格/销量/评分/评论数/店铺名与评分/配送时效/规格白名单（材质、颜色、风格、特点、品牌、表面工艺、主题、电压、功率、容量）/SKU 变体/主图与详情图/重量尺寸（**有明确单位才解析**）。路径见实现文档，此处不重复。

### 10.3 落库

| 表 | 写入内容 |
|---|---|
| `products` | 1 条：`source_type=tiktok_shop`、`source_ref=商品ID`、`status=draft`、`is_test=0`、`weight_g`、`dims_json`、`tiktok_category_id`、`attributes_json` |
| `product_fields` | 每字段 1 行：`key/value/unit/source/confidence=1.0/evidence` |
| `product_images` | 本地路径、角色（main/gallery/detail）、宽高、sha256、phash、排序 |
| `product_variants` | 变体名、`merchant_sku`、库存、价格、位置 |
| `media_assets` | `origin=tiktok`、`license_note`、`op=tts_import` |
| 文件 | `data/tts_import/<商品ID>_<时间>.json` 解析快照 |

## 11. 验收矩阵（基于 2026-11-29 实测）

| 编号 | 验收项 | 方法 | 实测结果 | 判定 |
|---|---|---|---|---|
| AC-01 | 店铺对象 → 草稿映射 | 合成官方商品 JSON 调 `openapi.build_draft` | 14 字段，`source=tiktok_shop_api`，证据含 `page_url/json_path/fetched_at`；`weight_g=450`、`dims=300/200/100mm`、`category_path=Home Supplies > Bedding` | ✅ |
| AC-02 | 建档写库 | 临时库 `commit`（不下载图） | `products=1`、`product_fields=14`、`product_variants=2`（库存 12 / 0 均保留） | ✅ |
| AC-03 | 幂等 | 同草稿重复 `commit` | `already=true`，行数不变，提示语正确 | ✅ |
| AC-04 | 不写采购成本 | 查 `product_fields` | `cost_cny` 0 行 | ✅ |
| AC-05 | 缺项标注 | 看 `missing_labels` | `采购成本(CNY)、类目、材质、颜色` | ✅ |
| AC-06 | 链接通道映射 | 合成 PDP 路由数据调 `pdp.build_draft` | 17 字段，重量解析 450g，SKU 变体 `Color: Amber` | ⚠️ 见 D-2 |
| AC-07 | 店铺通道真实取数 | `GET /tts/shop/products` | `400 E_TTS_CRED`（缺 `TTS_ACCESS_TOKEN`、`TTS_SHOP_CIPHER`）；旁证：不带 token 调 B1 报 `36009004`，说明**签名已通过、只缺令牌** | ❌ 阻塞（凭证） |
| AC-08 | 链接通道真实取数 | `POST /tts/preview` | `400 E_TTS_FETCH ProxyError`，20.4s | ❌ 阻塞（网络） |
| AC-09 | 端到端建档 | 真实商品 → 页面可见 | 库里 `products` 0 行 | ❌ 未验 |
| AC-10 | 前端入口 | 页面检查 | 只有「公开商品页」弹窗调 `/tts/preview`、`/tts/import`；店铺通道 4 个接口无 UI | ❌ 缺失 |
| AC-11 | 状态接口如实 | `GET /tts/status` | `link_channel.ready` 硬编码 `true`，与实测矛盾 | ❌ 见 D-1 |
| AC-12 | B4 类目资产契约 | 对照官方文档核对路径、鉴权、返回结构 | `GET /authorization/202405/category_assets`、`accessToken` 必带、无 query、返回 `cipher/target_market/category{id,name}`，与本项目实现一致 | ✅ 契约一致（实调待令牌） |
| AC-13 | B4 用途边界 | 检查是否被塞进导入链路 | 文档与实现均**不参与**取数建档；`category` 为业务类目，未被映射成商品类目 | ✅ |

**结论：映射层与建档层可用（AC-01~05 全过），取数层与 UI 层未通过。整条链路当前无法判"通过"。接口口径方面，B1~B4 已与官方文档逐条对齐（AC-12/13），剩余阻塞是凭证而非实现。**

## 12. 已知差距与待办

| 编号 | 问题 | 影响 | 建议 | 优先级 |
|---|---|---|---|---|
| D-1 | `/tts/status` 里 `link_channel.ready` 硬编码 `true` | 误导排障，页面提示"可用"但实际必失败 | 改成真实探测（带缓存），或返回 `ready=false, reason="shop.tiktok.com 不可达"` | P0 |
| D-2 | 页面没给物流信息时，`shipping_free` 被写成 `"否"` | **编造数据**，违反"不猜"原则 | 改为只在 `logistic.free_shipping` 存在时写；缺就进 `missing` | P0 |
| D-3 | 店铺通道无任何前端入口 | 功能不可点，形同半成品 | 商品档案页加「店铺通道」Tab：选店铺 → 商品列表 → 预览 → 建档 | P0 |
| D-4 | 缺 `access_token` / `shop_cipher` | 一切真实取数为 0 | **固定路径**：先起 `scripts/tts_callback.py`（常驻 8080）→ 点授权地址 → 回调带 `code` → 自动换令牌并调 B1 写回 `TTS_SHOP_CIPHER`。`code` 无补领接口，接收器必须先在线 | P0（阻塞项） |
| D-5 | `TTS_SHOP_ID` 被填成了 Service ID（与授权地址 `service_id` 同值） | 归档字段错，不影响调用 | 授权后以 `/authorization/202309/shops` 返回值为准覆盖 | P1 |
| D-6 | `product_images.source_url` 恒为 `None` | 图片来源只能从 `media_assets.prompt` 反查 | 落库时一并写 `source_url` | P2 |
| D-7 | `pdp.build_draft` 直接取 `source["region"]`，缺 key 抛 `KeyError` | 内部调用方传参不全时崩在 500 | 改 `source.get("region")` 并给默认 `us` | P2 |
| D-8 | 接口路径写死版本号（`202309` / `202405`） | 官方升版后需逐个改，且无兼容层 | 版本号收敛到常量表，升版只改一处；每次升版在本文 8.2 补一行变更记录 | P2 |

## 13. 里程碑

| 阶段 | 内容 | 完成判据 |
|---|---|---|
| M1 · 修补 | D-1、D-2、D-7 | 状态接口与实测一致；缺物流不再编"否" |
| M2 · 打通 | D-4 拿 token、D-5 纠正店铺 ID | `AC-07` 返回真实商品列表；C8 返回至少一条 `category_assets` |
| M3 · 可用 | D-3 补 UI | 页面上点完能出现一条完整档案（`AC-09`） |
| M4 · 打磨 | D-6、批量导入、图片失败重试 | — |

## 14. 附录

### 14.1 官方文档索引（唯一权威）

| 用途 | 官方地址 | 核对状态 |
|---|---|---|
| 已授权类目资产（B4） | `partner.tiktokshop.com/docv2/page/get-authorized-category-assets-202405` | ✅ 已逐字段核对：`GET /authorization/202405/category_assets`、`accessToken`、无 query、`data.category_assets[].{cipher,target_market,category{id,name}}` |
| 店铺列表 / 商品搜索 / 商品详情（B1–B3） | Partner Center → Document 中心对应页面 | ⚠️ 以本文 8.2 表为准，待逐页复核后回填链接 |

> 官方文档页是前端渲染，直接抓 HTML 取不到正文。核对时将官方页与静态镜像（`ttspa.docs.isaackogan.com/openapi/reference/operations/...`）对照，**以官方页为最终依据**。

### 14.2 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v1.0 | 2026-11-29 | 首版：双通道、字段映射、验收矩阵、7 条差距 |
| v1.1 | 2026-11-29 | 按官方文档补 B4 类目资产接口（含鉴权/无参/返回/用途边界）；凭证表补 `TTS_SERVICE_ID`、`TTS_REDIRECT_URI`；签名节加三个实测坑；错误码补 `36004004` 及 3 个本地码；新增 AC-12/AC-13 与 D-8；明确「官方文档为唯一权威」 |
