# Proposal

## Why

商品档案与选品结论要变成 TikTok Listing 才能上架。本变更按 D3 落地 Listing 七态、22 项预检、双闸门、版本失效与队列串行推进，并把上架台与产品发布队列两页按原型 1:1 实现。

## What Changes

- 五张 `lst_` 表：Listing 主表、版本快照、预检结果、类目映射、队列项；字段严格按教程 03 附录 A。
- Listing 七态与队列六态（以 D3 §4 为准）；状态转移强制，不按「档案状态只校验取值」放宽。
- R-01~R-14；22 项预检中第 4 项是提醒，第 15 项随属性闸门动态扩展，总数可能 >22。
- 14 条接口，按 D3 §7.2 逐条落地。
- 上架台 `listing.html`（七步条、KPI 5 张、Listing 表 7 列、操作台面板）与队列 `queue.html`（节奏、六态聚合、失败重试）1:1 照原型。
- **一店一国**：市场与语言由店铺国家带出，计划不许自选国家。
- **字段变更 → 版本 +1 → 旧预检失效**；拿旧结果放行视为缺陷。
- 不做多国混发、不做跨店批量生成、不做无限重试。

## Capabilities

### New Capabilities

- `listing/authoring`: Listing 七态、队列六态、R-01~R-14、22 项预检、版本失效、14 条接口的行为契约。
- `web/listing-ui`: 上架台与队列页的原型一致性、版本/预检/闸门展示口径。

### Modified Capabilities

（无：本域此前没有规格。）

## Impact

- `server/`：五张 `lst_` 表与迁移、listing 域四层、14 条接口、平台通道适配器（沙箱）。
- `web/`：`listing.html`、`queue.html` 与页面脚本、listing 接口客户端。
- `openspec/specs/`：新增 `listing/authoring`、`web/listing-ui`。
- 验收：D3 §12 的 AC-01~AC-12 逐条作为通过判据。
