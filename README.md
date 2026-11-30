# 通用电商工作台 · v3.4.0 对外脱敏版

> **这一份是可直接对外分发的干净包**：不含任何账号、AppKey / AppSecret / Token、Cookie、店铺、商品、素材、数据库和日志；第一次启动自动建一个空库，所有页面都从「待补 / 未配置」开始。
> 你填进 `.env` 的任何凭证都只留在你自己的机器上，不会进包、不进页面、不写日志。

一个**只在本机跑**的跨境电商运营台：1688 选品 → 商品档案 → 产品发布队列 → TikTok 采集/审核 → 图片/视频生产 → 发布工作台（图文/视频） → 复盘。10 个主页面共用同一套顶栏，内容区按页面需要排布。

- 只监听 `127.0.0.1:8790`，数据落本地 SQLite，不对外、不上传
- **视觉**：工作台自有页面用近黑 `#181818` + 米白 `#f3eee4` 的暗色编辑层，标题衬线、正文无衬线；平台页（1688 / TikTok / ins / 美图 / 商品档案）保留各自原生皮肤
- **总览**：能力矩阵九卡只讲功能与产出；「最近任务」按事件类型合并计数（×N）；首屏密度收紧，数字只读本机库
- 42 张表；空库启动，无任何历史业务数据
- **默认演示模式**：没填 `ARK_API_KEY` 时模型网关返回结构一致的 mock 结果，**不是真实调用，也不花钱**；右上角有「演示模式」
- 演示/测试数据一律 `is_test=1`；分享包里**不带**数据库、真实店铺、商品、账号或密钥
- 缺值统一写「待补」；没有凭证/快照时不生成候选、不伪造指标

---

## 一、最短装机（macOS / Linux）

要求 **Python 3.11+**（不需要 Docker / Node / MySQL）。

```bash
bash install.sh                                  # 建 venv、装依赖、生成 .env
.venv/bin/python app/server.py                   # 起服务（自动建库/迁移）
```

打开 <http://127.0.0.1:8790/>，再开 <http://127.0.0.1:8790/health>：`ok: true`、`tables >= 23`、`llm.mock: true`。

Windows（PowerShell）：

```powershell
py -3.11 -V
py -3.11 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python app\server.py
```

端口冲突改 `.env` 的 `WORKBENCH_PORT`。更细步骤见 `docs/装机指南.md`。

---

## 一·附、页面数据是前端写死的（演示数据层）

**不用建库、不用填任何数据**，打开页面就有样例可点：每处都是 `is_test=1` 的演示数据，右下角有「演示数据」角标。

实现只有两个文件，都在 `app/web/`：

| 文件 | 作用 |
|---|---|
| `mock-data.js` | 静态快照：各接口的样例 JSON（商品、货源、队列、采集、素材、计划、任务、账目…），图片是 `/demo/*.svg` 占位图 |
| `mock.js` | 在页面加载前接管 `fetch`：读接口返回快照，写接口返回成功回执（不落库、不真发平台）；顺带把 `/api/v1/.../asset_file` 之类缩略图换成本地占位图 |

26 个页面 `<head>` 里各有一行引用，顺序在页面脚本之前：

```html
<script src="/mock-data.js"></script>
<script src="/mock.js"></script>
```

- **要接真实后端**：地址栏加 `?live=1`，或控制台 `localStorage.setItem('wb_mock','0')` 后刷新（恢复后 `localStorage.setItem('wb_mock','1')`）。`live=1` 只对当前这次打开有效。
- **要改样例内容**：直接改 `mock-data.js` 里的 JSON，或让后端造好数据后跑 `.venv/bin/python scripts/build_mock_data.py` 重新抓一份快照。
- 演示层不改后端任何代码；后端库保持空库也能跑页面，`/health` 仍返回真实状态（首页「本机实时台账」的数字来自快照里的系统状态）。

---

## 二、10 个主页面（顶栏顺序固定）

| # | 页面 | 地址 | 说明 |
|---|---|---|---|
| 1 | 总览 | `/` | 三地时钟、三档发布节奏、六步生产线、待审核/待发布 |
| 2 | 商品档案 | `/pages/商品档案.html` | 商品（列表/卡片切换）/ 平台镜像；标题旁「功能说明」；空库时显示「暂无商品」；商品名直达全屏编辑页，抽屉保留字段证据、SKU、素材/源文件/28 天 |
| 3 | 1688 选品台 | `/pages/货源接入.html` | 1688 风格搜索、真实关键词接口、实时商详、候选池、转档；只读，不代下单 |
| 4 | 产品发布队列 | `/pages/产品发布队列.html` | **产品发布队列**（TikTok Shop Listing 上架）：商品档案点「确认并加入发布队列」→ 队列按 10/20/30/60 秒节奏逐条上传（补传图片、复检、提交、同步）；复检不过自动退回档案；当前沙箱落地 |
| 5 | TikTok 采集 · 素材 | `/pages/TikTok采集台.html` | 采集条目、关键词组、快照收件箱 + 素材库封面墙与大图观看同页；旧素材库地址自动跳到 `#library` |
| 6 | ins 采集 · 素材 | `/pages/Instagram参考库.html` | Instagram 原生版式：素材网格 / 信息流 / 列表、批次、同图、采集、只读详情同页；旧素材库地址自动跳到 `#samples` |
| 7 | 美图工作室 | `/pages/美图工作室.html` | 图片与视频合并：套图/A+详情/爆款复刻/带货图文 + 八段视频生产；每个入口先「01 选商品」，可从商品档案一键同步事实/卖点/图片；旧页保留深链 |
| 8 | 发布工作台 | `/pages/发布工作台.html` | **图文 / 视频内容发布**：发布日历、12 项预检、TikTok/IG 配额与冲突；沙箱，非真实发布；不处理商品 Listing |
| 9 | 任务中心 | `/pages/任务中心.html` | 后台任务、失败重试、事件 |
| 10 | 系统 | `/pages/系统.html` | 连接器、模型、数据库、边界 |

左栏另有：商品编辑 `/pages/商品编辑.html?id=<product_id>`（本地档案全屏编辑，TikTok 未接入时禁用上传/恢复）、上架编辑 `/pages/上架编辑.html?id=<listing_id>`、资金台账、经营日报、模型台等二级入口。顶栏由 `app/web/nav.js` 统一挂载，v3 样式由 `app/web/v3.css` 注入。

### 美图工作室的 DesignKit CLI 接入

页面 `#designkit` 直接读本机 `designkit` CLI，不把 Access Key 写进前端或日志：

- 已接入：连接状态 / 账户额度、最近任务、任务详情、详情自动轮询、产物预览、产物下载、新建任务（建房间/发送）、任务问询回复
- 已接入素材：附件合计 ≤22；图片 jpg/jpeg/png ≤20、视频 mp4/mov 1 个、文档 pdf/xls/xlsx/doc/docx/txt/ppt/pptx/mp3/wav/csv/md ≤3 个；回复上限为图片 10（带视频时 9）/ 视频 1 / 文档 1，合计 11
- 已接入导出：PPTX `display` / `editable`；仅当房间有已完成 PPT 产物时可导出，否则 CLI 返回 no PPT pages
- 已接入续跑：`resume`（仅 `recharge`），充值后从 `after_seq` 继续同一任务
- 发送任务必须勾选“按 DesignKit 实际账单扣美豆”，工作台不预估、不伪造消耗
- 接口：`GET /api/v1/designkit/status|rooms|room|file`、`POST /api/v1/designkit/upload|task|download|reply|export_pptx|resume`
- `auth login/logout`、`config access_token`、`feedback` 不进入页面：前两项属于凭据管理，后一项会打开本机客服页；仍在 CLI 终端操作
- CLI 路径优先读 `DESIGNKIT_BIN`，留空则从 PATH 找 `designkit`；CLI 本身是 Team Agent，没有逐项设计工具 API，页面按任务提示词接入

---

## 三、v3 新增的运营层（`/api/v1/ops/*`）

后端模块 `app/modules/m11_ops/api.py`，只做聚合与补动作，不复制各模块业务：

- `GET /overview`：时钟、三档发布节奏、生产线计数、工作卡、最近事件、待审核、排期
- `GET /queue`：Listing 队列 + 就绪度（100 − 20×硬错 − 5×警告）
- `POST /queue/night_package`：夜间草稿包（JSON + Markdown，只存草稿，不提交不发布）
- `GET /product_extra`：锁定字段、素材角色、TikTok 镜像、28 天表现、源文件
- `POST /product_lock` / `POST /variant_save` / `POST /variant_delete`
- `GET /import_scan` / `POST /import_create`：资料包成对扫描与建档（只复制归档，不解析内容）
- `GET /sourcing_stats` / `POST /offer_status` / `POST /sourcing_sync` / `GET /jobs`
- `GET /collect_groups` / `POST /collect_group_save` / `POST /collect_round_open` / `GET /collect_rounds`
- `GET /review_queue` / `GET /review_item` / `POST /review_start` / `POST /review_decide`
- `GET /autopilot` / `POST /autopilot_save`：自动发布开关（需至少 1 个 active 账号）
- `GET /connectors`：1688 / TikTok / 模型 / 数据库的真实状态
- `POST /ali1688_credentials` / `POST /ali1688_test` / `POST /ali1688_refresh`：本机凭证向导；只写 `.env`、热更新、3 条小搜索验证；页面不回显 Secret/Token
- `GET /local_image?path=`：只读 `data/` 与 `docs/模板库/` 下的本地图，防目录穿越

新增表（启动时自动建）：`ops_collect_groups`、`ops_collect_rounds`、`ops_review_decisions`、`ops_jobs`、`ops_autopilot`。

---

## 四、1688：可以接真实接口（只读）

配置方式有两种：

1. 打开 `pages/货源接入.html`，点右上角「接入 1688」，在弹窗里填 AppKey / AppSecret / AccessToken / RefreshToken，点「保存并测试」。凭证只写本机 `.env`（权限 600），保存后热更新当前进程，不用重启。
2. 手工配置 `.env`（模板见 `.env.example`）：

```bash
ALI1688_APP_KEY=
ALI1688_APP_SECRET=
ALI1688_ACCESS_TOKEN=
ALI1688_REFRESH_TOKEN=
ALI1688_API_BASE=https://gw.open.1688.com/openapi
ALI1688_MODE=auto
ALI1688_SEARCH_API=com.alibaba.fenxiao/product.keywords.search
ALI1688_DETAIL_API=com.alibaba.fenxiao/alibaba.fenxiao.productInfo.get
ALI1688_READ_APIS={}
```

- 客户端 `app/modules/m1_sourcing/openapi1688.py`：HMAC-SHA1 签名，`param2/1/{namespace}/{api}/{appKey}` 路径
- 选品台默认搜索 `product.keywords.search`、商详 `productInfo.get`，都可在 `.env` 覆盖；订单/物流/退款等买家接口按账号开通情况填 `ALI1688_READ_APIS`，没开通就显示 `false`
- 边界：**不下单、不付款、不改价、不退款、不改地址**
- 没有凭证：页面明确「未配置」，搜索返回 `configured=false + 空数组`，**不生成假候选**
- 只返回 `openOfferId` 的结果会标「待解密」，不冒充明文 `offerId`，也不允许入池

---

## 五、TikTok：只保留功能，不接真实调用

按分享给学员的要求，本机**不连接** TikTok Shop / 达人后台：

- 页面显示「未连接（学员自填）」；采集台只导入公开快照，单链接没有适配器时落失败记录，不写假指标
- 商品档案的「平台镜像」是只读本地镜像；学员填自己的店铺凭证后，再接平台适配器
- 发布台是沙箱/交接单，不写 live；自动发布开关默认关闭，开启前要求至少 1 个 active 账号

---

## 六、资料包导入（商品档案）

1. 把文件放进 `data/import_inbox/`；
2. 同目录、同文件名主干 = 一对：`xxx.jpg/png` + `xxx.xlsx/csv/pdf/html`；
3. 商品档案 →「导入资料包」→ 扫描 → 勾选 → 填标题 → 建档；
4. 建档为「草稿」，图片进 `media_assets`，资料进 `source_file`；**不解析 Excel/PDF 内容**，字段仍需人工核对。

扫描只认成对资料；单图/单资料会标「缺资料/缺图」，不建档。

---

## 七、自检

```bash
.venv/bin/python -m pytest tests -q          # 283 passed
curl -s http://127.0.0.1:8790/health         # db / worker / llm / version + 表数
```

页面验收（本机 Chrome）：

```bash
.venv/bin/python - <<'PY'
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="chrome")
    pg=b.new_page(); pg.goto("http://127.0.0.1:8790/pages/产品发布队列.html")
    print(pg.title())
    b.close()
PY
```

---

## 八、数据红线（违反即返工）

- 不写真实店铺、真实客户、真实凭证；演示数据一律 `is_test=1`
- 密钥、token、cookie 只进 `.env`
- 图片落本地并记录 `origin` + `license_note`，不直接引外链
- 抓不到就留空并标「待补」，不编造；不用行业均值补真实字段
- 分享包与页面不得出现个人主目录、外盘符绝对路径、任何密钥、旧品牌词

---

## 九、这一份「对外脱敏版」到底清掉了什么

| 项 | 处理 |
|---|---|
| 凭证 | 无 `.env`；只有全空的 `.env.example`。源码里不再有硬编码 AppKey / 账号名 / 打码尾号 |
| 数据 | 无 `data/`：无数据库、上传图、浏览器登录态、IG 会话、快照、日志、导出 CSV |
| 商品与内容 | 无真实店铺、账号、商品档案、Listing、素材、视频条目 |
| 路径 | 文档与代码里不出现个人主目录、外盘绝对路径 |
| 文档 | 只保留任务卡 / SOP / 模板库 / 装机 / 版本说明 / 三份对外使用说明；内部回执、证据、截图、派活包不进包 |
| 品牌 | 全包无旧品牌字样与 logo，顶栏用中性「电商工作台」标记 |
| 启动状态 | 首次 `bash install.sh` 建空库（42 张表、0 行业务数据），模型通道 mock，页面显示「未配置 / 待补」 |

要接自己的账号：复制 `.env.example` 为 `.env`，只填自己的 `ARK_API_KEY`、`ALI1688_*`、`IG_USERNAME`；凭证永远不会被打进分享包。
