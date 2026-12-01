# Design

## Context

- 见 `proposal.md` 的 Why。
- 现状：① `prd_products` 与 ② `prc_*` 已在；`server/` 按域四层组织；`web/` 已复用原型壳层；本域五张 `lst_` 表与两页尚未建立。
- 原型：`listing.html`（634 行）、`queue.html`（354 行）为唯一界面蓝本。
- 文档冲突：附录 A 末尾把 Listing 七态写成「预检中 / 已入队 / 发布中…」、队列六态写成「待入队 / 执行中 / 取消」，与 D3 §4.1/§4.2 及原型不一致。本变更以 **§4 与原型** 为准：Listing 七态 = 草稿 / 已预检 / 可提交 / 已提交 / 在线 / 被拒 / 暂停；队列六态 = 待修 / 排队中 / 上传中 / 已上架 / 被拒或失败 / 已暂停。字段名仍按附录 A 白名单。

## Goals / Non-Goals

**Goals:**

- 五张 `lst_` 表按附录 A 字段，店铺隔离在库层。
- 七态强制转移、队列串行推进、版本与预检绑定。
- 22 项预检可逐项复现，提醒/硬错/动态项口径正确。
- 两页 1:1 原型；页面不做判定。
- AC-01~AC-12 可复现。

**Non-Goals:**

- 多国混发、跨店批量生成、无限重试（D3 明确不做）。
- 真实 TikTok 通道；沙箱确定性即可。
- 发布计划与定时发布（⑤ 负责）。

## Decisions

1. **状态以 §4 为准**。七态与六态用英文码入库（draft/prechecked/ready/submitted/online/rejected/paused；needs_work/queued/uploading/listed/failed/paused），中文只在界面。转移图在应用层强制，非法转移 409。
2. **队列六态是队列项的聚合状态**，由 Listing 状态与队列项生命周期映射，不允许再建一套可独立编辑的 Listing 并行状态；`lst_queue_items.status` 只记录队列项自身状态。
3. **店铺隔离在库层**：`store_id` 非空 + 列表按店过滤；生成/写接口缺店铺直接 400。市场与语言由店铺国家映射（US/UK/CA→en），页面不提供选择。
4. **版本乐观锁**。写接口必须带当前版本；PATCH 版本 +1。预检结果绑定（target_type, target, version），版本不同即视为失效，不额外加 `invalidated` 列（附录 A 无此字段）。
5. **双闸门跑两次**：生成时与预检时；违规只红字阻断、草稿仍可落库，但不可放行。
6. **22 项预检可扩展**：检查定义是数据（编号、名称、硬错、判定函数、修法）；第 4 项硬错标记为 false；属性闸门每发现一条违规追加一条第 15 项，接口返回实际总数与逐项结果，页面按实际数量渲染。
7. **队列执行器用库表租约**：`FOR UPDATE SKIP LOCKED` 领取，`lease_until` 防重复；节奏 10/20/30/60 秒默认 20；推进前重跑预检；失败不自动重试，手工重试上限 1 次（attempts ≤2），超限置失败。
8. **沙箱通道确定性**：提交后自动置在线并生成 `SBX-*` 模拟商品编号；真实通道不可用返回 503，不伪装成功。
9. **时间字段的取舍**：附录 A 未列 `created_at/updated_at` 的表（listings、category_maps、queue_items）不额外加列，避免超出白名单；时间信息由 `lst_listing_versions.created_at`、`lst_prechecks.created_at` 与事件流承载。§8.2「全部表有创建/更新时间」与附录 A 冲突时，按用户指定的附录 A 为准。
10. **金额**：`lst_listings.price` 用整数分（USD cents），遵守 `AGENTS.md` 第 6 条；只有 ② 选品定价用 `numeric(12,2)`。

## 数据设计（五张 `lst_` 表，附录 A 白名单）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `lst_listings` | id / store_id（非空）/ product_id / title / status（七态）/ version / category_leaf / price（整数分）/ currency / language / source_snapshot | 店铺非空；唯一（store_id, product_id）且未归档；status 白名单 |
| `lst_listing_versions` | id / listing_id / version / payload / changed_by_kind / created_at | 唯一（listing_id, version）；只追加触发器 |
| `lst_prechecks` | id / target_type（listing\|publish）/ target_id / version / items / passed / created_at | 唯一（target_type, target_id, version）；同版本重跑覆盖 |
| `lst_category_maps` | id / internal_path / platform_leaf / verified / verified_at | 全局表，无店铺列 |
| `lst_queue_items` | id / store_id / listing_id / seq / status（六态）/ interval_sec / attempts / last_error / lease_until | 在队唯一（listing_id）部分索引；interval ∈ 10/20/30/60 |

索引：`lst_listings(store_id, status)`、`lst_listings(store_id, product_id)`、`lst_prechecks(target_type, target_id, version)` 唯一、`lst_queue_items(store_id, seq)`、`lst_queue_items(listing_id)` 在队唯一（queued / uploading）。

## 队列执行

1. 事务内 `SELECT ... WHERE status IN ('queued') AND (lease_until IS NULL OR lease_until < now()) ORDER BY seq FOR UPDATE SKIP LOCKED LIMIT 1`。
2. 置 `uploading` + `lease_until = now() + interval`。
3. 重跑预检；不过 → Listing 暂停、队列项 `needs_work`，继续下一条。
4. 提交沙箱 → `listed` + Listing 在线 + `SBX-*`；异常 → `failed`、attempts+1、last_error。
5. 失败项不自动重试；人工重试先预检，attempts 达 2 后拒绝。

## 接口（14 条，D3 §7.2）

列表/详情/生成/更新/单条预检/批量预检/放行/提交/暂停/恢复/同步/队列/事件/导出。错误码 400 缺店铺 / 404 不存在 / 409 版本或状态冲突 / 422 预检未过 / 503 通道不可用。

## 验收矩阵（D3 §12）

| 编号 | 判据 | 落地验证 |
|---|---|---|
| AC-01 | 无店铺生成被拒；换店市场语言随店变化，无市场下拉 | 生成接口 400 + 页面断言 |
| AC-02 | 同店同商品重复生成返回已有 Listing | 幂等生成用例 |
| AC-03 | 22 项逐项可失败，均有修法文案 | 每项正反例 |
| AC-04 | 第 4 项不过仍可 ready，页面显示提醒 | 预检用例 + 页面断言 |
| AC-05 | 主图 599 拦住、600 通过、1:1 只提醒 | 第 8 项用例 |
| AC-06 | 改标题版本 +1，旧预检不可放行 | 版本失效用例 |
| AC-07 | 手改标题加绝对化用语，第二次闸门拦住 | 双闸门用例 |
| AC-08 | 10 秒节奏两条间隔 ≥10 秒；推进前预检 | 队列执行器用例 |
| AC-09 | 连续失败到上限置失败，等待人工 | 重试上限用例 |
| AC-10 | 沙箱提交自动在线并带模拟编号 | 提交流程用例 |
| AC-11 | 草稿直接提交返回 409 | 状态机用例 |
| AC-12 | CSV 列与页面一致，含店铺与状态 | 导出用例 |

## Risks / Trade-offs

- [附录 A 与 §4/§8.2 冲突] → 按 §4 状态与附录 A 字段执行，冲突记录在此，评审时以本决定为准。
- [页面写死 22 项] → 接口返回实际总数，页面按数组渲染；第 15 项动态追加。
- [版本与预检绑定遗漏] → 放行/提交前校验 precheck.version == listing.version，不等即 409。
- [队列重复领取] → SKIP LOCKED + lease_until；测试并发领取同一条。

## Migration Plan

1. 迁移 0004 建五张 `lst_` 表、约束、索引、版本只追加触发器。
2. 旧 Listing 无店铺归入默认店并标「迁移补店」；无版本号预检作废；演示类目编号标「未核对」。
