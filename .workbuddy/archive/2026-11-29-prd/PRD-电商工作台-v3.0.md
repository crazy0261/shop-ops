# PRD｜电商工作台（合并版）v3.0

| 项 | 内容 |
|---|---|
| 版本 | **v3.0（2026-11-29）合并版**：平台全景 + TikTok 商城商品导入（原独立分册）并入一份 |
| 定位 | **唯一现行 PRD**。平台现状按代码与实测对齐；接口口径以 TikTok 官方文档为准 |
| 上游文档 | `docs/电商工作台粗略方案.md`（决策与查证，冲突以方案 V1–V23 为准）、`docs/电商工作台-UI原型-v2.html` |
| 实现说明 | `docs/TikTok商城一键导入商品档案.md`（m13 取数与映射细节，非需求文档） |
| 代码位置 | 后端 `app/modules/m0`–`m13`；导入 `app/modules/m13_tts_import/`；页面 `app/web/pages/`；脚本 `scripts/tts_callback.py`、`tts_selfcheck.py` |
| 交付形态 | 单机 Python 服务（Flask + SQLite）+ 静态多页前端（25 页）+ 命令行脚本 + Chrome 扩展（代执行） |
| 使用规模 | 单人运营；TikTok Shop 跨境店（现配 MY）；日采集 ≤ 500 条 |
| 代码事实 | 15 个后端模块（m0–m13，其中 m5 拆图文/视频两个）、292 个 HTTP 路由、73 张表、25 个页面 |
| 验收口径 | 以第 13 章逐条判定，不以「代码写完了」判定 |
| 归档说明 | 原 `电商工作台-PRD-v1.md`（开发前基线）、`PRD-电商工作台-平台版-v2.md`、`PRD-TikTok商城商品导入.md` 已归档到 `.workbuddy/archive/2026-11-29-prd/`，不再维护 |

---

## 1. 平台定位

把 TikTok Shop 跨境店从「选品 → 建档 → 内容 → 上架 → 发布 → 复盘」这一整条人肉流程收进一个本地工作台，**所有环节留痕、所有数字可复算、平台没给的数据一律标「待补」不编造**。

### 1.1 要解决的 7 个痛点（源自方案 §一）

| # | 痛点 | 平台对策 | 落点模块 |
|---|---|---|---|
| P1 | 选品靠刷，没有量化依据 | 采集曝光/点赞/带货标记，按规则打机会分排序 | m9 采集台、m2 选品 |
| P2 | 爆款衍生靠看 | 从结构抽模式，生成类似款/升级款方案 | m2 patterns、m9 |
| P3 | 算价靠 Excel，改汇率全表重算 | 定价模板 + 费率参数 + 汇率表，纯公式复算 | m3、m7 |
| P4 | 内容生成靠手写 | SEO 六槽位标题、详情图、SKU、主图批量生成 | m3、m4、m5 |
| P5 | 上架后不知改什么 | 3 天门槛 + 规则判定 + 报告 | m8 诊断 |
| P6 | 多平台采集靠手机逐个抄 | 六通道采集（TikTok 视频/商品、1688、拼多多、亚马逊、Ins） | m1、m9、m5 |
| P7 | 素材靠手翻 | 关键词检索 → 卡片列表 → 一键入库 | m9、m5 |

### 1.2 明确不做（避免开发期反复）

- 订单 / 履约 / 退款 / 物流：TikTok 后台已有。
- 无人确认的自动写回平台：A2 保守队列，逐条确认入队。
- 多用户 / 权限 / 审批：单人使用。
- 平台大盘词库（全站搜索量、在售商品数精确值）：拿不到，不编造。
- LLM 做判定：**LLM 只写不判**，判定走规则（V9/V22/V23）。

## 2. 用户与场景

**唯一角色：运营（单人）**，1–3 个店铺。

| 场景 | 触发 | 期望 |
|---|---|---|
| S1 早间选品 | 每天 9:00 | 看机会分前 20，挑 1–2 个词出衍生方案 |
| S2 搬货 | 看到 1688 好货源 | 20 条链接一次采集，失败逐条给原因 |
| S3 上新 | 采完准备上架 | 档案补全 → 核价 → 生成 Listing → 入发布队列 |
| S4 囤素材 | 刷 TikTok / Ins | 关键词检索 → 勾选 → 本地素材库 |
| S5 救品 | 上架 3 天没出单 | 诊断清单 → 报告 → 改一项 → 7 天后对比 |

## 3. 目标与当前实测

| # | 目标 | 可衡量结果 | 当前实测 |
|---|---|---|---|
| G1 | 采集不手工 | 单条入库 ≤ 15s | ✅ TikTok 通道已通（46 条真实数据），其余 5 通道未接 |
| G2 | 选品有依据 | 机会分排序 + 衍生方案 | ⚠️ 接口在（m2 selection），无数据 |
| G3 | 定价可复算 | 成本/利润/盈亏平衡误差 0 | ⚠️ 模板块在，无商品可算 |
| G4 | 诊断可执行 | 3 天门槛 → 规则判定 → 报告 | ⚠️ 接口在（m8），无指标数据 |
| G5 | 全链路可追溯 | 每条采集/发布/报告有记录有版本 | ✅ 表结构齐（events/tasks/证据字段），真实链路只走通采集段 |

## 4. 业务全景图

```mermaid
flowchart TB
    subgraph S1["① 选品与采集"]
        A1["TikTok 采集台<br/>m9 · 达人精灵"]
        A2["ins 参考库<br/>m5"]
        A3["1688 货源选品台<br/>m1"]
        A4["TikTok 商城商品导入<br/>m13 · 官方 Open API"]
    end

    subgraph S2["② 商品与内容"]
        B1["商品档案<br/>m2 · 字段证据 / 待补"]
        B2["Listing 生成与上架<br/>m3"]
        B3["图文工作台 / 美图工作室<br/>m4 / m5"]
        B4["视频工作台<br/>m9 · 八段生产线"]
    end

    subgraph S3["③ 发布"]
        C1["产品发布队列<br/>m3"]
        C2["发布工作台 / 发布计划<br/>m10"]
        C3["Chrome 扩展代执行<br/>浏览器侧落地"]
    end

    subgraph S4["④ 复盘"]
        D1["资金台账 / 核价结算<br/>m7"]
        D2["经营日报 / 单品诊断<br/>m8"]
    end

    A1 --> B3
    A2 --> B3
    A3 --> B1
    A4 --> B1
    B1 --> B2
    B1 --> B3
    B3 --> B4
    B2 --> C1 --> C2 --> C3
    C3 --> D1
    C3 --> D2
    D2 -.->|"改标题/图/价"| B2
```

## 5. 业务分层图

```mermaid
flowchart TB
    subgraph L1["① 接入层"]
        W1["25 个静态页面<br/>左侧 5 组导航"]
        W2["REST /api/v1/*<br/>292 个路由 · Flask Blueprint"]
        W3["CLI 脚本<br/>采集 / 授权 / 自检"]
        W4["Chrome MV3 扩展<br/>代执行平台操作"]
    end

    subgraph L2["② 应用层（编排）"]
        S1["采集编排<br/>m1 / m5 / m9 / m11"]
        S2["档案与 Listing 编排<br/>m2 / m3 / m13"]
        S3["内容生产编排<br/>m4 / m5 / m9 / m12"]
        S4["发布编排<br/>m10"]
        S5["经营编排<br/>m7 / m8"]
    end

    subgraph L3["③ 领域层"]
        D1["规则与阈值<br/>机会分 / 诊断判定 / 费率"]
        D2["物料生成<br/>标题六槽位 / 图 / 视频脚本"]
        D3["一致性护栏<br/>幂等键 / 必填项 / 待补"]
        D4["证据链<br/>来源 + JSON 路径 + 时间"]
    end

    subgraph L4["④ 基础设施层"]
        I1["core.db · SQLite 事务"]
        I2["core.workspace · 工作区隔离"]
        I3["m0_core · 任务队列 / 事件 / LLM 记账"]
        I4["media · 图片视频落盘 + pHash"]
        I5["config.settings · .env 凭证"]
    end

    subgraph L5["⑤ 外部系统"]
        E1["TikTok Shop Open API"]
        E2["达人精灵 KOLSprite"]
        E3["1688 开放平台"]
        E4["LLM（ARK）"]
        E5["汇率数据源"]
    end

    W1 --> W2
    W3 --> E1
    W4 --> E1
    W2 --> S1 & S2 & S3 & S4 & S5
    S1 --> D3
    S2 --> D3
    S2 --> D4
    S3 --> D2
    S4 --> D1
    S5 --> D1
    S2 --> I1
    S1 --> I4
    S1 --> E2
    S2 --> E1
    S1 --> E3
    S3 --> E4
    S5 --> E5
    I1 --> I2
    S4 --> I3
    S2 --> I5
```

## 6. 信息架构

左侧 5 组导航，暴露 13 个入口；另有 13 个二级页/工作页不经导航（从列表点进），**这是当前 IA 的主要债务**。

| 分组 | 页面 | 承载模块 | 状态 |
|---|---|---|---|
| **今天** | 运营总览 `/` | m11 | ⚠️ 有聚合接口，无数据 |
| **选品与档案** | 商品档案 / 商品详情 / 商品编辑 | m2、m13 | ✅ 接口完整，库内 0 条 |
| | TikTok商城（外链） | — | 外部跳转 |
| | 1688 选品台（货源接入） | m1、m11 | ⚠️ 无凭证，未通 |
| | 产品发布队列 | m3 | ⚠️ 无商品 |
| | 上架台 / 上架编辑 / 上架队列 | m3 | ⚠️ 接口完整，无数据 |
| **素材与学习** | TikTok 采集台 | m9 | ✅ **唯一有真实数据的页面（46 条）** |
| | TikTok 素材库 | m9 | ✅ |
| | ins 采集 · 素材 / ins 素材库 | m5 | ❌ 未接（C4：失败即停，换号） |
| **内容生产** | 美图工作室 | m5、m4 | ⚠️ 需 LLM/图像模型（当前 mock） |
| | 图文工作台 / 爆款图文库 / 模型台 | m4、m12 | ⚠️ 同上 |
| | 图文工作台 / 爆款图文库 / 模型台 | m9 | ⚠️ 脚本与产线在，未跑真实生成 |
| **发布与复盘** | 发布工作台 / 发布队列 | m10 | ⚠️ 计划表空 |
| | 任务中心 | m0 | ✅ 队列在（worker 5s 轮询），0 任务 |
| | 资金台账 | m7 | ⚠️ 无流水 |
| | 经营日报 | m8 | ⚠️ 无指标 |
| **系统** | 连接器与系统 | m0、m11 | ✅ 反映真实凭证缺口 |

## 7. 模块能力矩阵

| 模块 | 职责 | 路由数 | 主要表 | 现状 |
|---|---|---|---|---|
| m0_core | 底座：任务队列、事件、LLM 记账、导出、护栏 | 17 | `tasks`、`events`、`llm_calls` | ✅ 可用 |
| m1_sourcing | 货源接入（1688/上传/图片搜同款） | 15 | `sourcing_offers`、`suppliers`、`sourcing_batches` | ⚠️ 缺 1688 凭证 |
| m2_product | 商品档案、字段证据、必填模板、素材挂载 | 13 | `products`、`product_fields`、`product_variants`、`product_images` | ✅ 可用 |
| m3_listing | Listing 生成/预检/上架/发布队列 | 29 | `listings`、`m3_listing_*`、`tiktok_products` | ⚠️ 无商品可跑 |
| m4_image | 图文工作台：模板、生成、编辑、QA | 15 | `image_*`、`omni_generations` | ⚠️ 依赖模型凭证 |
| m5_studio | 参考库 + 商品图工作台 + Ins 采集 | 41 | `reference_*`、`image_sets` | ⚠️ Ins 未接 |
| m5_video | 视频工作台（m5 的视频侧拆分） | 14 | `video_*` | ⚠️ 未跑真实生成 |
| m6_publish | 发布作业（旧口径） | 15 | `publish_jobs`、`m6_*` | ⚠️ 与 m10 职责重叠 |
| m7_finance | 成本卡、盈亏、对账、汇率 | 12 | `m7_cost_cards`、`m7_settlements`、`m7_fx_rates` | ⚠️ 无流水 |
| m8_insight | 指标、日报、诊断 | 10 | `metrics_daily`、`m8_reports` | ⚠️ 无指标 |
| m9_studio | 采集台、爆款视频库、八段视频线 | 35 | `video_items`、`video_snapshots`、`productions` | ✅ 采集可用 |
| m10_publish | 发布计划、双平台预检、配额与证据 | 16 | `publish_plans`、`publish_plan_events` | ⚠️ 无计划 |
| m11_ops | 运营聚合、夜间包、收藏夹抓取、1688 连接器 | 42 | `ops_*` | ⚠️ 部分可用 |
| m12_designkit | 设计台会话、导出 PPTX | 10 | `content_items` | ⚠️ 试用态 |
| m13_tts_import | TikTok 商城商品一键导入（含类目资产） | 8 | 复用 m2 五表 | ⚠️ 映射可用，取数缺 token |

**技术债（需登记，不在本 PRD 解决）**：m9 路由挂在 `/api/v1/m6/*`、m10 挂在 `/api/v1/m7/*`，与模块号不一致；m6 与 m10 职责重叠（都叫发布）。

## 8. 核心业务链路

**L1 采集 → 素材库**：关键词 + 地区 + 点赞阈值 → 达人精灵搜索 → 快照入库 → 封面/去重 → 素材卡片 → 勾选进参考库。

**L2 货源 → 档案**：1688 关键词搜 → 报价池 → 详情回填 → 映射草稿 → 建档（`source_type=1688`）；或 TikTok 商城商品走 m13 双通道。

**L3 档案 → 上架 → 发布**：档案补全（必填按类目模板）→ 生成 Listing（标题六槽位 + 图 + SKU + 价格）→ 预检（合规/图片/价格）→ 入发布队列 → 发布计划（配额、时间）→ 扩展代执行 → 回写结果与证据。

**L4 内容生产**：参考图 → 模板 → 生成主图/详情图 → QA（尺寸/文案/水印）→ 挂档案；视频线按八段产出脚本 → 素材 → 成片。

**L5 复盘**：发布结果 → 成本卡 + 汇率 → 盈亏 → 每日指标 → 诊断（3 天门槛 + 规则）→ 报告 → 回到 L3 改动。

```mermaid
stateDiagram-v2
    [*] --> 草稿: 采集/导入建档
    草稿 --> 待补: 必填缺失
    待补 --> 待上架: 补齐通过预检
    草稿 --> 待上架: 字段齐全
    待上架 --> 队列: 确认入队
    队列 --> 已发布: 代执行成功
    队列 --> 失败: 预检/执行失败
    失败 --> 队列: 修正后重试
    已发布 --> 诊断中: 满 3 天
    诊断中 --> 已发布: 出报告并改动
```

### 8.1 导入链路（m13，两通道）

```mermaid
flowchart LR
    A1["商品档案页<br/>点「从 TikTok 商城导入」"] --> A2{"选通道"}
    A2 -->|"店铺通道（推荐）"| B1["GET 店铺列表<br/>拿 shop_cipher"]
    B1 --> B2["GET 商品列表<br/>翻页 page_token"]
    B2 --> B3["POST 预览<br/>取详情 → 生成草稿"]
    A2 -->|"链接通道"| C1["粘贴 PDP 链接<br/>读公开 HTML"]
    C1 --> C2["POST 预览<br/>解析路由数据"]
    B3 --> D["草稿：字段 + 证据 + 缺项 + SKU + 图"]
    C2 --> D
    D --> E{"人工确认"}
    E -->|"放弃/改"| A1
    E -->|"确认建档"| F["commit：事务写 5 表<br/>下载图片 + 存快照"]
    F --> G["商品详情页"]
    B1 -.->|"缺 token"| X1["E_TTS_CRED / 36009004"]
    C1 -.->|"本机不可达"| X2["E_TTS_FETCH"]
```

两条通道**只在「取数」分叉**，草稿结构与建档逻辑完全一致；换通道不需要改下游。

## 9. 功能需求

### 9.1 平台级（派生自 §1 的 7 个痛点，待评审确认）

| 编号 | 需求 | 规则 | 验收标准 |
|---|---|---|---|
| FR-P1 | 采集入库 | 关键词 + 地区 + 阈值 → 快照 → 去重入库 | 单条 ≤15s；重复采集不产生第二条 |
| FR-P2 | 选品有依据 | 按曝光/点赞/带货标记算机会分排序 | 前 20 可复算，公式可追溯 |
| FR-P3 | 档案必填校验 | 按类目模板校验，缺项进 `missing` | 缺项有中文标签，**不写假值** |
| FR-P4 | 定价可复算 | 成本 + 费率 + 汇率 → 售价与盈亏平衡 | 手工复算误差为 0 |
| FR-P5 | 发布保守队列 | 逐条确认、20s 间隔、结果留证 | 未确认不入队；失败有原因 |
| FR-P6 | 诊断可执行 | 满 3 天 → 规则判定 → 报告 → 改动项 | 报告可指到具体字段 |

### 9.2 功能需求：TikTok 商城商品导入（m13）

> 本节即原 `PRD-TikTok商城商品导入` 的 FR 清单，已并入本文件；单独文档不再维护。

| 编号 | 需求 | 规则 | 验收标准 |
|---|---|---|---|
| FR-01 | 通道选择 | 两通道共用同一套建档逻辑，仅在"取数"环节分叉 | 同一件商品走任一通道，落库结构一致 |
| FR-02 | 店铺列表 | 展示已授权店铺的名称、地区、店铺 ID | 能选到店铺；`cipher` 不展示明文 |
| FR-03 | 商品列表 | 分页拉取店铺商品，展示标题、状态、SKU 数、主图 | 翻页不重复、不丢页 |
| FR-04 | 预览 | 返回字段、图片、SKU、缺项、是否已存在；**不落库、不下载图** | 预览后 `products` 行数不变 |
| FR-05 | 建档 | 一件商品一条 `products`，`source_type=tiktok_shop`、`source_ref=商品ID`、`is_test=0` | 库里有且仅有一条 |
| FR-06 | 幂等 | 同商品重复导入返回已有档案 ID 与提示语 | 第二次调用 `already=true`，行数不变 |
| FR-07 | 字段证据 | 每字段一行 `product_fields`，带 `source`、`confidence=1.0`、`evidence`（URL+JSON 路径+时间） | 详情页能逐项回查 |
| FR-08 | 缺项标注 | 按类目模板算必填缺项，返回中文标签，**不写假值** | 缺项出现在 `missing_labels`，且对应字段不落库 |
| FR-09 | 图片 | 主图 + 详情图下载到本地，`origin=tiktok`，同图只留一份 | 落盘数 = 去重后数；失败只记 warning |
| FR-10 | 快照 | 每次建档在 `data/tts_import/<商品ID>_<时间>.json` 留一份解析结果 | 文件存在且内容为完整草稿 |
| FR-11 | 凭证状态 | `/tts/status` 如实反映两条通道可用性 | 不可用时 `ready=false`（**当前缺陷，见 D-1**） |
| FR-12 | 错误可诊断 | 每类失败给业务码 + 人话 + 下一步动作 | 见 10.6 错误码表 |

**本功能非目标**：不回写 TikTok（只读）；不做批量/定时抓取（一次一件）；不做图片二次加工（属 m4_image）；不猜采购成本（零售价 ≠ 成本）。

## 10. 外部系统对接清单

**这是平台能否产出真实数据的分水岭，逐条标注凭证与现状。**

| # | 系统 | 用途 | 认证方式 | 关键接口 | 配置项 | 现状 |
|---|---|---|---|---|---|---|
| X1 | **TikTok Shop Open API** | 店铺商品、类目资产、后续上架/指标 | `app_key + sign(HMAC-SHA256)`，令牌走 `x-tts-access-token` | `GET /authorization/202309/shops`、`GET /authorization/202405/category_assets`、`POST /product/202309/products/search`、`GET /product/202309/products/{id}` | `TTS_APP_KEY`、`TTS_APP_SECRET`、`TTS_ACCESS_TOKEN`、`TTS_SHOP_CIPHER`、`TTS_REGION` | ⚠️ key/secret 已配且**签名已通过平台校验**；仍缺 token 与 shop_cipher，业务接口取数为 0 |
| X1a | TikTok 授权服务 | 授权码换令牌 | `app_key + app_secret` 明文 query（**不走签名**） | `GET /api/v2/token/get`、`/api/v2/token/refresh` | `TTS_REDIRECT_URI`、`TTS_SERVICE_ID`、`TTS_REFRESH_TOKEN` | ⚠️ 可达，`app_key` 有效；`auth_code` 只能一次性换取，尚未拿到 |
| X2 | **达人精灵 KOLSprite** | TikTok 视频/带货数据采集 | 账号登录 → `token` 头 + `x-language: CN` | `POST /api/v1/login/account`、`POST /api/v2/video/search` | `data/.kolsprite_cred.json`、token 缓存 | ✅ **已通**，46 条真实数据入库；额度 10 次/天、单次 ≤40 条 |
| X3 | **1688 开放平台** | 货源搜索、商品详情 | `app_key + secret + access_token` | `com.alibaba.fenxiao/product.keywords.search`、`productInfo.get`（需另行开通） | `ALI1688_*`（6 项） | ❌ 未配任何凭证 |
| X4 | **LLM（ARK）** | 标题/文案/报告/脚本生成（**只写不判**） | `ARK_API_KEY` | 文本/视觉/图像/视频/音频五类模型 | `ARK_API_KEY`、`ARK_MODEL_*` | ❌ 未配 → 全站 mock 演示模式 |
| X5 | 汇率 | 成本与售价换算 | 数据源拉取或手工录入 | 写 `m7_fx_rates` | — | ⚠️ 表在，无数据 |
| X6 | Chrome MV3 扩展 | 无 API 的平台操作代执行 | 本地服务 + 扩展消息 | `/api/v1/m7/browser_mark_done` 回写 | — | ⚠️ 通道在，未跑真实发布 |

### 10.1 TikTok Shop 应用与店铺档案

以下为已确认的实际参数，**这是唯一口径**，后续排障不再靠猜：

| 项 | 值 | 配置位置 | 说明 |
|---|---|---|---|
| 服务商 Service ID | `7712398811005421318` | `TTS_SERVICE_ID` | 用于拼授权地址，**不是** shop_id |
| App Key | `6m1in9l5tbliq` | `TTS_APP_KEY` | 已通过平台校验（报错停在 token 层，不是 key 层） |
| App Secret | 40 位，已配（脱敏 `020c…3k2`） | `TTS_APP_SECRET` | **不写入本文档、不进日志**，`.env` 权限 600 |
| 店铺 ID | `7712398811005421318` | `TTS_SHOP_ID` | 与 Service ID 同值，真实性以 `shops` 接口返回为准；业务接口入参是 `shop_cipher` 而非它 |
| 授权回调 | `http://localhost:8080/callback` | `TTS_REDIRECT_URI` | Partner Center 登记的必须与此**完全一致**（含端口、无尾斜杠） |
| 授权入口 | `https://services.tiktokshop.com/open/authorize?service_id={TTS_SERVICE_ID}` | 由 Service ID 拼出 | 只负责跳转，不产生凭证 |
| 业务 API Base | `https://open-api.tiktokglobalshop.com` | `TTS_API_BASE` | 与商城站 `shop.tiktok.com` 不同域，**商城站不通不代表接口不通** |
| 授权 API Base | `https://auth.tiktok-shops.com` | `TTS_AUTH_BASE` | 只用于换/续令牌 |
| 默认区域 | `MY`（马来） | `TTS_REGION` | 与店铺实际区域需用 `shops` 返回核对 |

### 10.2 授权与令牌链路（图 3）

**关键约束：`auth_code` 一次性、约 10 分钟失效、只在授权成功那次 302 跳转里出现。** 错过就只能重新授权，没有补领接口——这是当前唯一的硬阻塞点。

```mermaid
sequenceDiagram
    autonumber
    actor OP as 运营
    participant BR as 浏览器
    participant AU as 授权服务 services.tiktokshop.com
    participant CB as 本地回调接收器 localhost 8080
    participant TK as 令牌服务 auth.tiktok-shops.com
    participant API as 开放平台 open-api.tiktokglobalshop.com
    participant ENV as .env
    participant DB as workbench.db

    OP->>BR: 打开授权地址 service_id
    BR->>AU: 登录 + 确认授权
    AU-->>BR: 302 跳转 localhost:8080/callback?code=xxx&state=yyy
    BR->>CB: 携带 code 请求本地
    CB->>TK: GET /api/v2/token/get app_key+app_secret+auth_code
    alt code 有效
        TK-->>CB: access_token + refresh_token + 有效时长
        CB->>ENV: 写回 TTS_ACCESS_TOKEN / TTS_REFRESH_TOKEN
        CB->>API: GET /authorization/202309/shops（不带 shop_cipher）
        API-->>CB: shops[].id / .name / .region / .cipher
        CB->>ENV: 写回 TTS_SHOP_CIPHER / TTS_REGION
        CB->>API: GET /authorization/202405/category_assets
        API-->>CB: category_assets[].cipher / target_market / category
        CB-->>OP: 授权完成，刷新页面
    else code 过期或已用
        TK-->>CB: 36004004 invalid auth code
        CB-->>OP: 重新授权，旧的 code 不能复用
    end
    Note over CB,API: 商品导入主链路：products/search → products/{id} → build_draft → importer.commit
    CB->>DB: 落 products / product_fields / variants
```

**令牌续期**：`access_token` 到期前用 `refresh_token` 走 `/api/v2/token/refresh`（`grant_type=refresh_token`）静默续期，续期失败才回到上面的完整授权。**不允许**在业务请求报 `105004` 时自动弹授权页打断用户。

### 10.3 签名算法（6 步，顺序不可改）

1. 取全部 **query** 参数，剔除 `sign` 与 `access_token`（`access_token` 走请求头，本来就不该在 query 里）。
2. 按参数名 **ASCII 升序**，拼成 `{key}{value}` 首尾相连——**不是** `key=value&` 形式。
3. 前缀请求 **path**（含版本号，如 `/product/202309/products/search`，不含域名与 query）。
4. 有 body 时后缀**紧凑 JSON**（`separators=(",", ":")`，无空格无换行），且必须与真正发出去的字节一致；无 body 不拼。
5. 前后各包一次 `app_secret`：`{secret}{path}{paramString}{bodyString}{secret}`。
6. `HMAC-SHA256`（key = `app_secret`），取**十六进制小写**。

**三个高频坑（均已实测踩过）**

| 坑 | 现象 | 正确做法 |
|---|---|---|
| 把 `shop_cipher` 传给了 `shops` 接口 | `36009004` 凭证被拒 | `shops` 与 `category_assets` 属授权域，**不带** `shop_cipher` |
| 用 GET 调商品搜索 | 参数无法进 body，报错或空结果 | 商品搜索**必须 POST**，且 body 参与签名 |
| body 序列化与发送不一致 | `105002` 签名不通过 | 签名与发送用同一份字符串，不二次 `json.dumps` |

### 10.4 接口详规

#### X1-1 已授权店铺列表

| 项 | 内容 |
|---|---|
| 方法与路径 | `GET /authorization/202309/shops` |
| 鉴权 | `app_key` + `sign`；**不带** `shop_cipher` |
| 入参 | `page_size`（≤50）、`page_token` |
| 返回 | `shops[]`：`id`（店铺 ID）、`name`、`region`、`cipher`（后续所有业务接口的入参） |
| 用途 | 一次性拿到 `shop_cipher` / 真实 `shop_id` / 区域，写回 `.env` |
| 状态 | ⚠️ 签名层已通过；缺 token 时返回 `36009004` |

#### X1-2 已授权类目资产（本次新增）

| 项 | 内容 |
|---|---|
| 方法与路径 | `GET /authorization/202405/category_assets` |
| 文档 | `partner.tiktokshop.com/docv2/page/get-authorized-category-assets-202405`（**唯一权威**，冲突以它为准） |
| 鉴权 | `app_key` + `sign` + **`x-tts-access-token`（官方 Authorizations 标注 `accessToken`，必带）**；**不带** `shop_cipher` |
| 入参 | **无 query、无 body**（不分页） |
| 返回 | `data.category_assets[]`：`cipher`（加密串，形如 `TTP_XF90ig…`，不解密）、`target_market`（如 `US`）、`category{ id, name }` |
| 用途 | 查「伙伴被授权了哪些**业务类目**」，`cipher` 作为 **affiliate partner 系列接口**的 `category_asset_cipher` 入参；官方示例类目为 `id=3 / Customer Support` |
| 边界 | `category` 是**业务类目**，**不是商品类目**。**不参与**商品导入；商品类目走 `products/{id}` 的 `category_chains`，两者不可混用 |
| 状态 | ✅ 已接（`GET /api/v1/tts/shop/category-assets`）；因缺 token 尚未实调 |

**官方原文**：

> Retrieves the list of business category assets authorized by a partner for an app. … and obtain the corresponding category asset cipher for use as an **input parameter in affiliate partner related APIs**.

按官方口径落成四条结论：

| 项 | 官方口径 | 对本项目的影响 |
|---|---|---|
| 鉴权 | `accessToken`（即 `x-tts-access-token`） | 缺 token 时**不能**调，别指望它是免令牌探活接口 |
| 参数 | 无 query、无 body | 不需要 `shop_cipher`，也不需要类目 ID |
| 返回 | `cipher`（加密串，`TTP_*`，**不解密**）、`target_market`、`category{id,name}` | `category` 是**业务类目**（示例 `Customer Support`），**不是商品类目** |
| 用途 | 给 **affiliate partner** 接口传 `category_asset_cipher` | **与商品导入无关**；商品类目走 X1-4 的 `category_chains` |

**硬规则**：`category_assets` 只做「授权体检 + 联盟侧备用」，**不参与**导入的取数与建档；将来做联盟选品时，`cipher` 原样透传给 `category_asset_cipher`，不解码、不映射。

#### X1-3 商品列表搜索

| 项 | 内容 |
|---|---|
| 方法与路径 | `POST /product/202309/products/search` |
| 鉴权 | `app_key` + `sign` + `x-tts-access-token` + `shop_cipher` |
| query | `page_size`、`page_token`（与 body 同时带，均参与签名） |
| body | `page_size`（1–100）、`status`（`DRAFT` / `ACTIVATE` / `SELLER_DEACTIVATED` 等） |
| 返回 | `products[]`、`next_page_token` |
| 限制 | 单页上限 100，翻页只能用 `next_page_token`，不支持 offset |
| 状态 | ❌ 缺 token / cipher，`400 E_TTS_CRED` |

#### X1-4 商品详情

| 项 | 内容 |
|---|---|
| 方法与路径 | `GET /product/202309/products/{product_id}` |
| 鉴权 | 同 X1-3（需 `shop_cipher`） |
| 返回（取值路径） | `name`、`description`、`category_chains[]`、`main_images[]`、`skus[]`（价格/库存/销售属性）、`package_weight`、`package_dimensions`、`status`、`shop` |
| 用途 | 建档主数据源，交给 `openapi.build_draft` 映射 |
| 状态 | ❌ 同上 |

#### X1a-1 授权码换令牌

| 项 | 内容 |
|---|---|
| 方法与路径 | `GET /api/v2/token/get` |
| 鉴权 | `app_key` + `app_secret` **明文 query**（注意：与业务接口的签名体系完全不同） |
| 入参 | `app_key`、`app_secret`、`auth_code`、`grant_type=authorized_code` |
| 返回 | `access_token`、`refresh_token`、`access_token_expire_in`、`refresh_token_expire_in`（秒） |
| 限制 | `auth_code` **一次性、约 10 分钟**；换过即废 |
| 状态 | ⚠️ 接口可达；用假 code 实测返回 `36004004`，证明 `app_key` 有效 |

#### X1a-2 令牌续期

| 项 | 内容 |
|---|---|
| 方法与路径 | `GET /api/v2/token/refresh` |
| 入参 | `app_key`、`app_secret`、`refresh_token`、`grant_type=refresh_token` |
| 返回 | 新的 `access_token` 与过期时间（`refresh_token` 可能同时轮换，按返回覆盖） |
| 状态 | ❌ 未取得 `refresh_token` |

### 10.5 凭证清单（10 项）

| 变量 | 含义 | 从哪拿 | 缺失时的表现 | 现状 |
|---|---|---|---|---|
| `TTS_APP_KEY` | 应用标识 | Partner Center → App 详情 | `Invalid 'app_key'` | ✅ 已配 |
| `TTS_APP_SECRET` | 签名密钥 | 同上（可重置） | `105002` 签名不通过 | ✅ 已配（已更新为新值） |
| `TTS_SERVICE_ID` | 服务商 ID | 授权地址里的 `service_id` | 授权页打不开 | ✅ 已配 |
| `TTS_REDIRECT_URI` | 回调地址 | 应用配置里登记 | 授权后不跳回，拿不到 code | ✅ 已配 |
| `TTS_ACCESS_TOKEN` | 访问令牌 | `token/get` 换取 | `36009004` / `E_TTS_CRED` | ❌ **缺** |
| `TTS_REFRESH_TOKEN` | 续期令牌 | 同上 | 令牌到期即断 | ❌ **缺** |
| `TTS_SHOP_CIPHER` | 店铺凭证 | `shops` 接口 | `105006` / `E_TTS_CRED` | ❌ **缺** |
| `TTS_SHOP_ID` | 店铺 ID | `shops` 接口 `id` | 仅用于展示与对账 | ⚠️ 值待核对 |
| `TTS_REGION` | 站点区域 | `shops` 接口 `region` | 价格币种/链接区域偏差 | ⚠️ 现为 `MY` |
| `TTS_MODE` | 运行模式 | 手工 | — | ✅ `auto` |

### 10.6 错误码对照

| code | 含义 | 常见成因 | 处置 |
|---|---|---|---|
| `36004004` | auth code 无效（实测） | code 过期、已用过、redirect 不一致 | 重新授权，一次一码 |
| `36009004` | 凭证被拒（实测） | 缺 `x-tts-access-token`；或给授权域接口传了 `shop_cipher` | 补 token；授权域接口去掉 cipher |
| `36009005` | access_token 无效（实测） | 令牌过期或被重置 | `refresh` 续期，失败重授权 |
| `105002` | 签名不通过 | secret 不匹配、query 混入不该参与的字段、body 序列化不一致 | 按 10.3 六步重算 |
| `105004` | token 过期 | 超过有效期 | 静默 refresh |
| `105005` | 无接口权限 | App 未勾选 Catalog/Product scope | Partner Center 加 scope |
| `105006` | cipher 与令牌不匹配 | 把 `shop_id` 当 `cipher` 填 | 用 `shops` 返回的 `cipher` |
| `E_TTS_CRED` | 本地：凭证不全 | `.env` 缺项 | 按 10.5 补齐后重启 |
| `E_TTS_API_NET` | 本地：网络不通 | 代理/防火墙拦 `open-api` 域 | 检查出口，勿与商城站混淆 |
| `E_TTS_FETCH` | 本地：公开页抓取失败 | `shop.tiktok.com` 不可达 | 走官方 API 通道 |
| `E_TTS_PARSE` | 本地：页面结构变了 | PDP 改版 | 补解析规则或改用 API |

### 10.7 商品字段映射（接口 → 档案）

| 档案字段 | 取值路径 | 说明 |
|---|---|---|
| `title` / `title_en` | `.name` | 同名双写，英文标题直接用平台标题，不机翻 |
| `description` | `.description` | 富文本转文本 |
| `category_path` | `.category_chains` | 拼 `A > B > C` |
| `tiktok_category` | 叶子类目 `local_name` | 用于类目模板匹配 |
| `price_min` / `price_max` | `.skus[].price` | 取 SKU 极值，币种随 `currency` |
| `currency` | `.skus[].price.currency` | 缺失回落 `TTS_REGION` |
| `shop_name` / `shop_id` | `.shop.name` / `.shop.id` | 店铺维度对账 |
| `weight_g` | `.package_weight` | 单位换算到克（支持 G/KG/LB/OZ） |
| `dims` | `.package_dimensions` | 统一换算到毫米（L/W/H） |
| `status` | `.status` | 平台商品状态 |
| `tiktok_product_id` | `.id` | 幂等键 `source_ref` |

**永远不映射的字段**：`cost_cny`（采购成本只有 1688 或手工能给）、`shipping_free`（平台未给物流信息，**不得默认「否」**，缺陷见 15.2 的 D-2）、`brand`（接口无此字段时不伪造）。这些一律进 `missing`。

### 10.8 额度与限制（必须显式建模，不许静默降级）

| 系统 | 限制 | 超限表现 | 平台对策 |
|---|---|---|---|
| TikTok Shop Open API | 按 App 配额（Partner Center 可查），单页 ≤100 | 平台限流（本地未实测到 429） | 串行调用 + 25 s 超时 + `next_page_token` 翻页 |
| TikTok 授权服务 | `auth_code` 一次性、约 10 分钟 | `36004004` | 回调即时换码，落 `.env` |
| 达人精灵 | 10 次/天、单次 ≤40 条 | `RESOURCE_LIMIT`（HTTP 200，**非 429**） | 多排序轮换去重，用满单次条数 |
| TikTok 发布 | 队列逐条 20 s | 平台限流 | A2 保守队列，逐条确认 |
| 1688 | 按应用权限开通 | `105005` 类错误 | 未开通的接口在页面上标「待补」，不假装调通 |

## 11. 数据模型（73 张表，按域分组）

| 域 | 表 |
|---|---|
| 底座 | `workspaces`、`tasks`、`events`、`llm_calls`、`schema_meta` |
| 商品 | `products`、`product_fields`、`product_images`、`product_variants`、`media_assets`、`asset_lineage` |
| 货源 | `suppliers`、`sourcing_offers`、`sourcing_batches` |
| Listing/上架 | `listings`、`listing_events`、`m3_listing_details`、`m3_listing_images`、`m3_listing_submissions`、`tiktok_products`、`tiktok_categories` |
| 内容 | `image_sets`、`image_set_assets`、`image_generations`、`image_edits`、`image_qa`、`image_prompt_versions`、`image_style_threads`、`image_batches`、`image_publications`、`omni_generations`、`prompt_*`、`content_items` |
| 视频 | `video_items`、`video_snapshots`、`video_cases`、`video_diagnoses`、`video_user_issues`、`patterns`、`productions`、`production_directions`、`production_events`、`generated_videos` |
| 参考/Ins | `reference_collections`、`reference_items`、`reference_snapshots` |
| 发布 | `publish_plans`、`publish_plan_events`、`publish_jobs`、`m6_job_meta`、`m6_publish_attempts`、`accounts`、`stores` |
| 财务 | `finance_accounts`、`finance_entries`、`m7_cost_cards`、`m7_fx_rates`、`m7_settlements`、`m7_recon_runs` |
| 经营 | `metrics_daily`、`m8_reports`、`m8_data_gaps`、`selection_runs`、`selection_cards`、`m2_selection_runs`、`m2_market_inputs` |
| 运营 | `ops_jobs`、`ops_collect_groups`、`ops_collect_rounds`、`ops_review_decisions`、`ops_autopilot` |

**落库三条硬规则**：一件商品一条 `products`（`source_type + source_ref` 幂等）；每个字段一行 `product_fields`（带 `source` + `evidence`）；平台没给的字段**不写**，进 `missing`。

## 12. 非功能需求

| 类别 | 要求 | 现状 |
|---|---|---|
| 部署 | 单机、单进程，`127.0.0.1:8790` 仅本机 | ✅ |
| 存储 | SQLite 单文件 `data/workbench.db`，启动自动迁移（当前 v3） | ✅ 启动登记 42 张核心表，库内实际 73 张（含模块自建表） |
| 并发 | 线程化 Flask + 后台 worker 5s 轮询 | ✅ |
| 幂等 | 导入按 `source_type + source_ref`；采集按视频 ID；发布按 job 键 | ✅ 导入侧已验证 |
| 证据链 | 字段级证据、发布证据、报告可回溯 | ✅ 字段侧已验证 |
| 不造假 | 缺数据标「待补」，不估算、不倒推成本、不编物流 | ⚠️ 发现 1 处违反（见 15.2 D-2） |
| 安全 | `.env` 600、令牌只走请求头、不写日志 | ✅ |
| 可观测 | `/health`、`/api/v1/m0/system_status`、任务中心、错误码人话化 | ✅ |
| 额度 | 外部额度显式报错（`RESOURCE_LIMIT`），不静默降级 | ✅ 达人精灵侧已验证 |

## 13. 验收矩阵（2026-11-29 实测）

### 13.1 平台级

| 编号 | 验收项 | 证据 | 判定 |
|---|---|---|---|
| AC-P1 | 服务可启动、表自动迁移 | `/health` 200；启动日志「42 张表，migrate ok」 | ✅ |
| AC-P2 | 采集链路产出真实数据 | `video_items=46`（duvetcover/US，点赞 4,626–212,000） | ✅ |
| AC-P3 | 商品建档链路 | 临时库跑 `products=1/fields=14/variants=2`，幂等通过 | ✅ 逻辑可用 |
| AC-P4 | 真实商品入库 | `products` 表 0 行 | ❌ 未发生 |
| AC-P5 | TikTok 官方取数 | `/tts/shop/*` 全部 `400 E_TTS_CRED`（缺 token / cipher） | ❌ 阻塞 |
| AC-P5a | TikTok 应用鉴权是否有效 | 不带 token 调 `shops` → `36009004`（报的是 token 头，不是签名）；假 code 换令牌 → `36004004`（报的是 code，不是 app_key） | ✅ 密钥与签名已通过平台校验，只差授权码 |
| AC-P6 | 1688 货源 | 无凭证，`sourcing_offers=0` | ❌ 未接 |
| AC-P7 | 内容生成（图/视频） | `ARK_API_KEY` 未配 → mock | ❌ 演示态 |
| AC-P8 | 发布链路 | `publish_plans=0`、`listings=0` | ❌ 未发生 |
| AC-P9 | 财务与复盘 | `finance_entries=0`、`metrics_daily=0` | ❌ 未发生 |
| AC-P10 | 状态接口如实 | `/tts/status` 的 `link_channel.ready` 硬编码 `true`，与实测矛盾 | ❌ 缺陷 |

### 13.2 TikTok 商城商品导入（m13）

| 编号 | 验收项 | 方法 | 实测结果 | 判定 |
|---|---|---|---|---|
| AC-01 | 店铺对象 → 草稿映射 | 合成官方商品 JSON 调 `openapi.build_draft` | 14 字段，`source=tiktok_shop_api`，证据含 `json_path/fetched_at`；`weight_g=450`、`dims=300/200/100mm`、`category_path=Home Supplies > Bedding` | ✅ |
| AC-02 | 建档写库 | 临时库 `commit`（不下载图） | `products=1`、`product_fields=14`、`product_variants=2`（库存 12 / 0 均保留） | ✅ |
| AC-03 | 幂等 | 同草稿重复 `commit` | `already=true`，行数不变 | ✅ |
| AC-04 | 不写采购成本 | 查 `product_fields` | `cost_cny` 0 行 | ✅ |
| AC-05 | 缺项标注 | 看 `missing_labels` | `采购成本(CNY)、类目、材质、颜色` | ✅ |
| AC-06 | 链接通道映射 | 合成 PDP 路由数据调 `pdp.build_draft` | 17 字段，重量 450g，SKU 变体 `Color: Amber` | ⚠️ 见 D-2 |
| AC-07 | 店铺通道真实取数 | `GET /tts/shop/products` | `400 E_TTS_CRED`；旁证：不带 token 调 B1 报 `36009004`，说明签名已过、只缺令牌 | ❌ 阻塞（凭证） |
| AC-08 | 链接通道真实取数 | `POST /tts/preview` | `400 E_TTS_FETCH ProxyError`，20.4s | ❌ 阻塞（网络） |
| AC-09 | 端到端建档 | 真实商品 → 页面可见 | `products` 0 行 | ❌ 未验 |
| AC-10 | 前端入口 | 页面检查 | 只有「公开商品页」弹窗；店铺通道 4 个接口无 UI | ❌ 见 D-3 |
| AC-11 | 状态接口如实 | `GET /tts/status` | `link_channel.ready` 硬编码 `true` | ❌ 见 D-1 |
| AC-12 | B4 类目资产契约 | 对照官方文档核对路径/鉴权/返回 | `GET /authorization/202405/category_assets`、`accessToken` 必带、无 query、返回 `cipher/target_market/category{id,name}` | ✅ 契约一致（实调待令牌） |
| AC-13 | B4 用途边界 | 检查是否被塞进导入链路 | 文档与实现均不参与取数建档；`category` 为业务类目，未映射成商品类目 | ✅ |

**平台结论：骨架完整（15 模块 / 292 路由 / 73 表 / 25 页），真实数据只跑通了「采集」一段。选品→建档→上架→发布→复盘的主干仍是空跑。**

**导入功能结论：映射层与建档层可用（AC-01~05 全过），取数层与 UI 层未通过。接口口径已与官方文档逐条对齐（AC-12/13），剩余阻塞是凭证而非实现。**

## 14. 与已废弃 v1.0 的差异（留档）

> v1.0（原 `电商工作台-PRD-v1.md`，写于开发前的 PostgreSQL/Docker 口径）已归档不再维护，差异留档备查；**本文件为唯一现行 PRD**。

| # | v1.0 写法 | 实际实现 | 处理 |
|---|---|---|---|
| E1 | 数据库 PostgreSQL + Docker | SQLite 单文件，无 Docker | 以 v2 为准，v1 待回改 |
| E2 | 单一 Python 服务 + 扩展 | 已扩到 15 模块、292 路由、25 页 | v2 已覆盖 |
| E3 | 菜单 4 组 14 入口 | 实际 5 组 13 入口 + 13 个隐藏页 | 建议补「视频工作台/图文工作台」入口 |
| E4 | KOLSprite 不采用（V10/V11） | 采集台已用 KOLSprite 跑通 46 条 | **决策已反转**，需补一条决策记录 |
| E5 | 无 TikTok 商城商品导入 | m13 已实现双通道 | v2 新增，需纳入 FR |
| E6 | 无设计台/资金台账/经营日报页面 | 均已存在 | v2 补入信息架构 |

## 15. 差距、风险与优先级

### 15.1 平台级

| 优先级 | 事项 | 影响 |
|---|---|---|
| P0 | 缺 `TTS_ACCESS_TOKEN` / `TTS_SHOP_CIPHER` | 官方取数为 0，商品链路无法启动。**获取路径已确定**：打开授权地址 → 回调 `localhost:8080/callback?code=` → 换令牌 → `shops` 取 cipher（见 10.2） |
| P0 | 授权码一次性、约 10 分钟失效，无补领 | 授权时必须有接收器在线，否则每次都要重来 |
| P0 | 缺 `ALI1688_*` | 货源链路整条不可用 |
| P0 | 缺 `ARK_API_KEY` | 内容生产、诊断报告全部 mock |
| P0 | `/tts/status` 的 `link_channel.ready` 硬编码、`shipping_free` 缺数据写「否」 | 状态误导 + 编造数据 |
| P1 | m6 / m10 发布职责重叠 | 后续维护踩坑 |
| P1 | 13 个页面无导航入口 | 功能找不着 |
| P2 | 路由前缀与模块号错位 | 排查成本 |
| P2 | `stores` 表 0 行，店铺未建模 | 多店汇总（A5）无法落地 |

### 15.2 TikTok 商城商品导入（m13）

| 编号 | 问题 | 影响 | 建议 | 优先级 |
|---|---|---|---|---|
| D-1 | `/tts/status` 里 `link_channel.ready` 硬编码 `true` | 误导排障，页面提示"可用"但实际必失败 | 改成真实探测（带缓存），或返回 `ready=false, reason` | P0 |
| D-2 | 页面没给物流信息时，`shipping_free` 被写成 `"否"` | **编造数据**，违反"不猜"原则 | 只在 `logistic.free_shipping` 存在时写；缺就进 `missing` | P0 |
| D-3 | 店铺通道无任何前端入口 | 功能不可点，形同半成品 | 商品档案页加「店铺通道」Tab：选店铺 → 商品列表 → 预览 → 建档 | P0 |
| D-4 | 缺 `access_token` / `shop_cipher` | 一切真实取数为 0 | **固定路径**：先起 `scripts/tts_callback.py`（常驻 8080）→ 点授权 → 回调带 `code` → 自动换令牌并调 B1 写回 cipher。`code` 无补领接口 | P0（阻塞） |
| D-5 | `TTS_SHOP_ID` 被填成 Service ID（与 `service_id` 同值） | 归档字段错，不影响调用 | 授权后以 `shops` 返回的 `id` 覆盖 | P1 |
| D-6 | `product_images.source_url` 恒为 `None` | 图片来源只能从 `media_assets.prompt` 反查 | 落库时一并写 `source_url` | P2 |
| D-7 | `pdp.build_draft` 直接取 `source["region"]`，缺 key 抛 `KeyError` | 传参不全时崩在 500 | 改 `source.get("region")` 并给默认 `us` | P2 |
| D-8 | 接口路径写死版本号（`202309` / `202405`） | 官方升版需逐个改，无兼容层 | 版本号收敛到常量表，升版改一处 | P2 |

## 16. 里程碑

| 阶段 | 内容 | 完成判据 |
|---|---|---|
| M1 打通数据入口 | 走一次授权补 TikTok token / cipher、1688 凭证、ARK Key | 三个 `status` 接口全部 `ready=true` |
| M1.5 修缺陷 | D-1（状态如实）、D-2（不编物流）、D-7（region 兜底） | 状态接口与实测一致；缺物流不再写「否」 |
| M2 主干闭环 | 1 件商品走完 导入→档案→Listing→入队；补 D-3 店铺通道 UI | `listings` ≥ 1，队列有记录；`AC-09` 通过 |
| M3 发布与复盘 | 1 次真实发布 + 1 份日报 | `publish_plans` ≥ 1、`metrics_daily` ≥ 1 |
| M4 体验收敛 | 补导航入口、并掉 m6/m10、D-6/D-8 | 导航覆盖全部页面 |

## 17. 附录

### 17.1 TikTok 授权操作 SOP（照做即可，不含代码）

1. 确认 Partner Center 里登记的回调是 `http://localhost:8080/callback`，与 `TTS_REDIRECT_URI` **逐字一致**（协议、端口、路径、有无尾斜杠都算）。
2. 确认本机 `8080` 未被占用；被占用就两边同时改端口，改一处必失败。
3. 启动回调接收器（`scripts/tts_callback.py`），保持在线。
4. 打开 `https://services.tiktokshop.com/open/authorize?service_id=7712398811005421318`，登录并点「授权」。
5. 浏览器跳回 `localhost:8080/callback?code=...`，接收器即时用 code 换令牌，写回 `.env`，再调 `shops` 与 `category_assets` 补 `TTS_SHOP_CIPHER` / `TTS_REGION`。
6. 重启 8790 服务，`GET /api/v1/tts/status` 应返回 `missing=[]`。

**常见失败点**：先点了授权、后启动接收器（code 已丢）；重复点授权导致旧 code 失效；回调地址在 Partner Center 与本机不一致。

### 17.2 本次信息增量的核对状态

| 信息 | 来源 | 核对状态 |
|---|---|---|
| Service ID / App Key / App Secret / 回调地址 | 你提供 | ✅ 已入 `.env`，`app_key` 与签名经平台校验通过；secret 因缺真实 code 尚未完成端到端验证 |
| 店铺 ID `7712398811005421318` | 你提供 | ⚠️ 与 Service ID 同值，待 `shops` 返回后覆盖 |
| `GET /authorization/202405/category_assets` | 你给的官方文档页 | ✅ 已按官方正文核对：`accessToken` 必带、无 query/body、返回 `cipher / target_market / category{id,name}`；`category` 为**业务类目**（示例 `Customer Support`），已在 10.4 明确不进导入链路 |
| `shops` 不带 `shop_cipher` | 本地实测 | ✅ 传了会 `36009004` |
| 商品搜索必须 POST | 本地实测 | ✅ GET 不通 |

### 17.3 官方文档索引（唯一权威）

| 用途 | 官方地址 | 核对状态 |
|---|---|---|
| 已授权类目资产（B4 → 10.4 X1-2） | `partner.tiktokshop.com/docv2/page/get-authorized-category-assets-202405` | ✅ 已逐字段核对：`GET /authorization/202405/category_assets`、`accessToken`、无 query、`data.category_assets[].{cipher,target_market,category{id,name}}` |
| 店铺列表 / 商品搜索 / 商品详情（B1–B3） | Partner Center → Document 中心对应页面 | ⚠️ 以 10.4 表为准，待逐页复核后回填链接 |

> 官方页为前端渲染，直接抓 HTML 取不到正文；核对时与静态镜像（`ttspa.docs.isaackogan.com/openapi/reference/operations/...`）对照，**仍以官方页为最终依据**。官方文档与本文件冲突 → 先改本文件，再改代码。

### 17.4 名词表（业务语言）

| 术语 | 定义 | 易混点 |
|---|---|---|
| 店铺通道 | 通过官方 Open API 读取店铺商品 | 需要授权，数据最全 |
| 链接通道 | 粘贴商品详情页 URL，读公开 HTML | 不需要授权，但本机网络不通 |
| 店铺授权 | 商家在 TikTok 侧允许本应用读其店铺数据的一次性动作 | 授权完成 ≠ 拿到凭证 |
| 授权码 auth_code | 授权瞬间由 TikTok 拼在**回调地址**上返回的临时码，约 10 分钟、只能用一次 | 换 token 的唯一凭据，丢了只能重新授权 |
| access_token | 调 Open API 的令牌，放请求头 `x-tts-access-token` | 有有效期，过期用 `refresh_token` 续 |
| shop_cipher | 接口里代表"哪个店铺"的加密串 | **不是 shop_id**，不可互换；由 `shops` 返回 |
| 类目资产 cipher | 代表"哪个**业务类目**"被授权，`TTP_*` 前缀 | 与商品类目无关，只给联盟接口用 |
| 草稿 draft | 归一化后的商品数据（字段/图/SKU/缺项/证据） | 草稿不落库 |
| 建档 commit | 把草稿写进 5 张表并下载图片 | 幂等，重复调用返回已有档案 |
| 待补 | 必填但来源没给的字段 | 是"缺"，不是"可以随便填个值" |
| 字段证据 | 每字段的来源 + JSON 路径 + 抓取时间 | 存在 `product_fields.evidence` |

### 17.5 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v2.0 | 2026-11-29 | 平台全景重写：15 模块 / 292 路由 / 73 表 / 25 页，含业务全景图与分层图 |
| v2.1 | 2026-11-29 | 第 9 章扩写为接口级详规：应用档案、授权时序、签名 6 步与三个坑、4 个业务接口 + 2 个令牌接口、10 项凭证、11 条错误码、字段映射与不映射清单、额度表；补授权 SOP 与核对状态 |
| v2.2 | 2026-11-29 | 按官方文档校正 `category_assets`：`accessToken` 必带、无 query/body、`cipher` 形如 `TTP_*`、`category` 为业务类目（非商品类目） |
| **v3.0** | 2026-11-29 | **合并为单一 PRD**：并入原 `PRD-TikTok商城商品导入`（FR-01~12、AC-01~13、D-1~D-8、字段映射）；新增第 9 章功能需求；原 v1.0 与两份分册归档不再维护 |
