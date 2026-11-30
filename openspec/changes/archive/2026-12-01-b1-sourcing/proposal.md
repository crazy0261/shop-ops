# Proposal

## Why

B1 货盘与档案此前按「四个页面」自行发挥：多出 `product-detail.html` 独立页，三个页面版式与 `app/ui-v0.2` 原型不一致。本变更把范围收回到 D1 的定义，按原型 1:1 重做三页，并把商品详情收敛为档案页右侧抽屉。

## What Changes

- 八张表（`src_*` 四张、`prd_*` 四张）及约束、索引，字段严格按教程 01 附录 A，不超出。
- 候选五态与档案七态；页签是查询条件，状态是数据。
- 规则内核 R-01~R-12，全部为领域层纯函数，可脱离数据库单测。
- 18 条接口，按 D1 §7.2 逐条落地。
- 三个页面 (`collect-1688.html`、`products.html`、`product-edit.html`) 1:1 照原型：壳层与 `:root` 色值直接复用，版式、区块顺序、列数、文案、交互不改。
- **BREAKING**：删除 `product-detail.html` 独立页及其入口；商品详情改由 `products.html` 右侧抽屉承载。
- 不做收藏同步、TikTok 商城导入、采购操作台：三项在 D1 §13.3 未裁决，本变更不接接口、不产生业务数据。

## Capabilities

### New Capabilities

- `web/sourcing-ui`: 本域三页的界面一致性、抽屉详情、范围排除与「判定只由后端出」的展示约束。

### Modified Capabilities

- `products/archive`: 原「四页可达」改为三页可达，商品详情 MUST 由档案页右侧抽屉承载，不再有独立详情页。
- `sourcing/candidate-pool`: 明确 B1 仅交付搜索、入池、决策、建档；收藏同步、TikTok 导入、采购操作台不提供接口与业务数据。

## Impact

- `server/`：八张表与迁移、规则层、18 条接口、1688 适配器。
- `web/`：三页 HTML 与页面脚本、接口客户端；删除 `product-detail.html` 与 `src/pages/product-detail.ts`。
- `openspec/specs/`：新增 `web/sourcing-ui`，修改 `products/archive`、`sourcing/candidate-pool`。
- 验收：D1 §12 的 AC-01~AC-14 逐条作为通过判据。
