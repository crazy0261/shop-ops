# Proposal

## Why

店铺是全局归属的定义者：一店一国、别名唯一、凭据只存密文、有业务数据的店不能删。本变更按 D8 补 `cfg_stores` 约束、新增三张 `cfg_` 表，并落地三个配置页面。

## What Changes

- `cfg_stores` 已存在：**用迁移补字段与约束，不 drop、不重建，旧数据保留**。
- 新增 `cfg_accounts` / `cfg_plugins` / `cfg_credentials` 三张表；字段严格按教程 08 附录 A。
- R-01~R-14；凭据加密端口；12 条接口 + AC-06 所需的删除接口（§7.2 明确记录的清单缺口）。
- 三个页面 1:1 照原型：`stores.html`、`store-accounts.html`、`plugins.html`。
- **国家必填**，同一国家可有多家店；**别名 ≤12 字且全库唯一（含停用店）**。
- **凭据只存密文**，页面只显掩码，掩码由后端生成；不提供查看明文与复制明文，导出也只有掩码。
- **有 Listing / 发布计划 / 资金 / 指标记录的店只能停用不能删**，删除不级联；测试店不可删（接口 409 + 按钮置灰）。
- **两套凭据分表分字段**：店铺令牌不得用于发内容；插件固定三条（1688 / 达人精灵 / DesignKit），只可增改不可删。

## Capabilities

### New Capabilities

- `settings/config`: 店铺、账号、插件、凭据、删除判定、加密与审计、接口行为。
- `web/settings-ui`: 三个页面原型一致性、掩码展示、删除置灰与切店口径。

### Modified Capabilities

（无：本域此前没有规格。）

## Impact

- `server/`：`cfg_stores` 迁移补强、三张新 `cfg_` 表、settings 域四层、加密端口、13 条接口。
- `web/`：三个页面与页面脚本、settings 接口客户端。
- `openspec/specs/`：新增 `settings/config`、`web/settings-ui`。
- 验收：D8 §12 的 AC-01~AC-15 逐条作为通过判据。
