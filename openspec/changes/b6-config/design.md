# Design

## Context

- 见 `proposal.md`。`cfg_stores` 已有 9 字段与别名/国家/状态约束；三张新表与三页尚未建立。
- 原型：`stores.html`（425 行）、`store-accounts.html`（208 行）、`plugins.html`（361 行）。
- §7.2 明确记录「删除店铺」不在 12 条接口内，但 AC-06 要求删除；本变更补 `DELETE /settings/stores/{id}`。

## Decisions

1. **`cfg_stores` 只补不重建**：迁移只加约束/索引（已有别名 ≤12 忽略大小写唯一、国家非空、状态二值、测试标记不可清空），旧数据保留。
2. **凭据信封加密**：主密钥环境注入；`cfg_credentials.cipher_text` 存密文，`masked` 由加密端口生成；无明文列。读取写 `core_audits`（无值）。
3. **删除判定单函数**：四类业务数据（Listing / 发布计划 / 资金 / 指标日报）一次查清；有任一 → 409；测试店 → 409；空店删除不级联业务数据，但级联删除账号与凭据（同店附属）。
4. **两套凭据**：`holder_type ∈ store|creator`，字段分开；店铺 token 不被内容发布适配器引用。
5. **插件三键**：`kind ∈ ali1688|daren|designkit` 唯一；无删除接口；config 按白名单字段校验。
6. **账号**：平台号 `@` 开头；唯一（店, 平台号）；授权三态。
7. **切店在壳层**：写本机、全量重载、清选中、越界详情退回列表；停用店不出现在选择器，默认第一条启用店。

## 数据设计（四张 `cfg_` 表，附录 A）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `cfg_stores`（已有） | id / name / alias / country / authorization_url / status / is_test / created_at / updated_at | 别名 ≤12 唯一；国家非空；状态二值；测试标记不可清空 |
| `cfg_accounts` | id / store_id / platform_handle / display_name / auth_status / quota_text / created_at | 唯一（store, platform_handle）；平台号 @ 开头；auth_status 三值 |
| `cfg_plugins` | id / kind / config / last_test_at / last_test_result | kind 三值唯一；config 白名单 |
| `cfg_credentials` | id / holder_type（store\|creator\|plugin）/ holder_id / field_key / cipher_text / masked / key_version / updated_at | 唯一（holder_type, holder_id, field_key）；无明文列 |

索引：`cfg_accounts(store_id, auth_status)`、`cfg_credentials(holder_type, holder_id)` 唯一、`cfg_plugins(kind)` 唯一。

## 验收矩阵（D8 §12）

AC-01 一店一国；AC-02 别名；AC-03 打码；AC-04 不回显；AC-05 导出掩码；AC-06 删除限制；AC-07 不级联；AC-08 测试店；AC-09 停用；AC-10 切店；AC-11 记忆；AC-12 账号唯一；AC-13 两套凭据；AC-14 插件三条；AC-15 审计。

## Migration Plan

1. 迁移 0009：补 `cfg_stores` 约束/索引，建三张新表。
2. 旧本机 1688 配置导入 `cfg_plugins`；无归属的 TikTok 凭据归「迁移默认店」并标「待复核」；环境变量兜底凭据不写库。
