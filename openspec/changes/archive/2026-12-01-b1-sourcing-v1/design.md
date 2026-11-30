# Design

## Context

B0 已交付：会话、七张 `core_` / `cfg_stores` 表、统一错误信封、队列领取、三进程与前端登录壳。B1 是第一个业务域，上游依据为 `docs/new/域设计-01-货盘与档案.md`（下称 D1）的 §3 模型、§4 状态、§5 规则 R-01~R-12、§7 十八条接口、§8 八张表、§9 四个页面；字段清单以 `docs/new/教程-01-货盘与档案.md` 附录 A 为准。

约束：`app/` 旧系统只读；domain 层不 import fastapi/sqlalchemy；未知写 null 并登记缺口；队列只用库表；时间 `timestamptz`；金额整数分；B1 不引入新的第三方框架。

## Goals / Non-Goals

**Goals:**

- 8 张跨店共用表与库层约束一次迁移建齐，可回滚。
- R-01~R-12 落到不依赖数据库的纯函数，正反用例齐全。
- 18 条接口可被真实调用，错误码与 D1 §7.1 一致。
- 四个页面可达，判定全部来自后端，缺值统一「待补」。
- AC-01~AC-14 逐条可复现。

**Non-Goals:**

- 不做收藏同步、TikTok 商城公开页导入、采购操作台（D1 §13.3 Q-01~Q-03 未裁决）。
- 不做状态转移图拦截：七态与五态只做枚举白名单。
- 不建用户、权限、租户体系；不引入 Redis / Celery / 第三方 UI 框架。
- 不做真实 1688 写操作与真实电商上架。

## Decisions

### 1. 领域包结构与依赖方向

`server/app/domains/sourcing/` 下按 `domain/`、`application/`、`infrastructure/`、`api.py` 四层组织：规则、状态、值对象与端口定义放 `domain/`（纯 Python，可脱离数据库单测）；用例编排与事务边界放 `application/`；psycopg 仓储与 1688 适配器放 `infrastructure/`；路由只做入参校验、调用用例、组装响应。`domain/` 不得 import fastapi / sqlalchemy，由 B0 的架构测试兜底。

选择理由：与方案-02 §13 一致，规则可单测；未选把这些逻辑写进路由文件——规则会与事务、框架耦合，无法覆盖 12 条规则的正反用例。

### 2. 八张表与迁移顺序

新增 `0002_b1_sourcing` 迁移，建表顺序：`src_suppliers` → `src_categories` → `src_candidates` → `src_import_batches` → `prd_products` → `prd_field_evidence` → `prd_assets` → `prd_variants`。字段严格按教程 01 附录 A：

| 表 | 字段 |
|---|---|
| `src_suppliers` | id / name / channel / rebuy_rate / rating / ship_48h / dropship / cross_border / score / created_at / updated_at |
| `src_candidates` | id / workspace_id / source_type / external_id / title / supplier_id / decision / raw_payload / created_at / updated_at |
| `src_import_batches` | id / workspace_id / filename / fingerprint / status / counts / created_at |
| `src_categories` | id / platform / path / required_fields / created_at |
| `prd_products` | id / workspace_id / title / status / category_id / origin / created_at / updated_at |
| `prd_field_evidence` | id / product_id / field_key / source_type / confidence / value_path / value_raw / collected_at / is_missing |
| `prd_assets` | id / product_id / file_id / role / sort_no / license_note / fingerprint / created_at |
| `prd_variants` | id / product_id / variant_name / merchant_sku / stock / price_cents / promo_price_cents / created_at |

跨店共用：8 张表都不加店铺列；`workspace_id` 用固定常量（单租户），不写随机默认值，否则幂等唯一索引会失效。完整度与就绪度不入库，查询时由规则函数计算。

选择理由：字段不超出附录 A，避免后续迁移反复；未选把完整度做成数据库生成列——它依赖类目模板与证据，生成列无法跨表计算。

### 3. 状态值：库内英文码，界面中文

- 候选：`to_compare` / `focus` / `backup` / `not_adopted` / `converted`，显示为待比较 / 重点看 / 备选 / 不采用 / 已建档。
- 档案：`draft` / `completed` / `ready` / `locked` / `listed` / `archived` / `rejected`，显示为草稿 / 已补全 / 可上架 / 已锁定 / 已上架 / 已归档 / 已驳回。

库层用 CHECK 白名单；接口只校验目标值是否在白名单内，不校验相邻推进。显示层做码到中文的映射。

选择理由：与 B0 的英文码一致，避免中英混存；未选中文入库——排序、比较与跨库迁移都更脆弱。

### 4. 规则内核为纯函数

`domain/rules.py` 提供 12 个纯函数：入池校验、批上限、编号归一、缺失值判定、供应商总分、置信度、保护字段、完整度、就绪度、素材判重、变体上限、证据完整性。输入是普通数据结构，输出是判定结果或逐条原因；不读环境、不连库。

完整度：分子 = 已覆盖的类目必填项数，分母 = 类目必填项数 × 100；未选类目或类目无模板返回「待补」而不是 0。就绪度：缺主图 = 差；缺必填 = 警告；完整度 < 90 且有图且无缺项 = 警告；否则正常。

选择理由：D1 要求 12 条规则不连数据库单测；未选把判定塞进 SQL——难以覆盖空值、类目切换与冲突组合。

### 5. 幂等、去重与部分成功

- 候选：唯一索引 `(workspace_id, source_type, external_id)`，`external_id` 为空的行豁免（部分索引）；重复提交命中唯一键后更新变化字段。
- 文件层：导入批次保存内容指纹；素材唯一 `(product_id, fingerprint)`，重复挂接返回「已判重」。
- 导入提交：逐行校验；合法行在批次事务内写入，坏行记入 `counts` 的失败/跳过并附原因；单行数据库异常用 SAVEPOINT 隔离，MUST NOT 因一行坏拖垮整批。
- 变体：全量替换，规则层先检查 ≤20 再写库；数据库触发器作为兜底。

选择理由：D1 R-03/R-10/R-11 与 AC-04/AC-10/AC-11；未选“整批失败”——与“允许部分成功”冲突。

### 6. 事务边界

建档（候选 → 档案 + 证据 + 素材 + 变体）在单一事务内完成，任一步失败整体回滚，候选状态不变；导入提交按批次一个事务，行级 SAVEPOINT 隔离坏行；素材挂接与变体保存各自单事务。领域事件与业务变更同事务写入 `core_events`。

### 7. 1688 适配器

`infrastructure/ali1688.py` 实现端口：关键词搜索只读；未配置、鉴权失败、限流、空结果四种情况分别翻译为中文提示与稳定错误码。空结果是正常结果（提示「这次没找到匹配货源」），其他三种返回 503 `adapter.unavailable` 或对应错误码；MUST NOT 返回演示商品。详情能力不可用时返回已有字段 + 能力缺项。

选择理由：D1 §9.5 与 AC-01；未选在页面拼地址——违反「只有接口客户端层能发请求」。

### 8. 接口与错误码

18 条接口按 D1 §7.2 原路径实现，前缀 `/api/v1/sourcing` 与 `/api/v1/products`；分页 20/50/100 + 总行数；本域接口不接受店铺参数。错误映射：400 入参非法 / 404 对象不存在 / 409 状态冲突或保护字段未覆盖 / 422 规则不通过（逐条原因） / 503 适配器不可用。所有写接口接受幂等键。

### 9. 前端四页与判定来源

`web/src` 新增本域接口客户端（一域一文件）、选品台 / 档案 / 编辑 / 详情四页与必要的共享组件。页面只渲染后端返回的完整度、就绪度、缺口与能否入池；档案页底部分页用「总行数 + 页码 + 每页条数」的真实分页，不用通用分页组件；导出在前端把当前筛选结果拼成 CSV，文件名 `商品档案_<工作区>_<时间戳>.csv`，不含凭据。壳层与登录态沿用 B0，页头不显示店铺归属。

### 10. 被排除的三项能力

收藏同步、TikTok 商城公开页导入、采购操作台不建接口、不建表、页面不提供假入口。选品台相关页签在 B1 隐藏或显示「未接入」且不可操作；等 D1 §13.3 裁决后另开变更。

## Risks / Trade-offs

- [1688 详情能力长期不开通，档案永远缺重量尺寸] → 缺项进缺口清单；不伪造；② 的成本结论要能表达「因缺重量无法算运费」。
- [证据只追加导致数据量增长] → 按（档案, 字段, 采集时间）索引；只取最新一条用于展示，旧证据按需回查。
- [逐行 SAVEPOINT 增加导入开销] → B1 单批上限 50 行，开销可接受；大批量留到后续批次优化。
- [中文显示映射遗漏] → 状态码到中文的映射集中在一个映射表，前端不散落判断。
- [完整度口径依赖类目模板，模板只有五类] → 无模板一律「待补」，不套用最接近的模板。

## Migration Plan

1. 在空库与现有 B0 库上执行 `alembic upgrade head`，新增 8 张表；`alembic downgrade -1` 可整套回滚。
2. 类目五类模板与必要基础数据用迁移内的幂等插入（按平台 + 路径判重），重复执行不重复插。
3. `.env` 与 B0 相同；1688 适配器未配置时服务可启动，搜索返回「未连接」。
4. 回滚代码时保留数据库：B0 的七张表不受影响，B1 新表可单独删除。

## Open Questions

- D1 §8.2 要求“全部表必有创建时间与更新时间”，教程 01 附录 A 对 `src_import_batches`、`src_categories`、`prd_field_evidence`、`prd_variants` 只列了创建时间。B1 按附录 A 执行；若要与 §8.2 对齐，需要补 `updated_at`，由用户裁决。
- D1 §13.3 Q-04 的“供应商参考分”属于 ② 选品定价，本域只提供候选池五项总分；两边口径在 ② 开工前对齐。
