# Proposal

## Why

选品定价需要一个可复算的判定：先算六项成本与保本价，再给三维分数和三词结论。本变更按 D2 落地成本卡、市场输入、评分批次与结论，并把 `pricing.html` 按原型 1:1 实现。

## What Changes

- 四张 `prc_` 表：成本卡（可按店覆盖）、市场输入、评分批次、定价结论；字段严格按教程 02 附录 A。
- 规则内核 R-01~R-11：缺采购价不出分、缺市场价封顶、硬门槛优先、三词结论、指纹复算。
- 8 条接口，按 D2 §7.2 逐条落地。
- 选品定价页 1:1 照 `app/ui-v0.2/pricing.html`：KPI 5 张、批次条、排名表九列、选品卡抽屉，壳层与 `:root` 色值直接复用。
- **金额列 MUST 用 `numeric(12,2)`，不用整数分**。这条覆盖 `AGENTS.md` 第 6 条在本域的口径。
- **判定值域只有 `worth` / `watch` / `pass` 三个英文词**；中文（值得做 / 观察 / 不做）只在界面展示。
- 不做批量导入成本、不做按类目批量设费率（D2 §7.2 明确不加）。

## Capabilities

### New Capabilities

- `pricing/scoring`: 成本卡、市场输入、评分批次、定价结论、R-01~R-11 与 8 条接口的行为契约。
- `web/pricing-ui`: 选品定价页与原型一致性、排名表与选品卡、判定英文值到中文界面的映射。

### Modified Capabilities

（无：本域此前没有规格。）

## Impact

- `server/`：四张 `prc_` 表与迁移、pricing 域四层、8 条接口、汇率透传。
- `web/`：`pricing.html` 与页面脚本、pricing 接口客户端。
- `openspec/specs/`：新增 `pricing/scoring`、`web/pricing-ui`。
- 验收：D2 §12 的 AC-01~AC-12 逐条作为通过判据。
