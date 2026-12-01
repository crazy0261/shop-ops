# Design

## Context

- 见 `proposal.md`。`core_files` / `core_events` 已在；本域四张 `plt_` 表与两页尚未建立。
- 原型：`system.html`（298 行）、`models.html`（598 行）。
- 冲突：健康五维在 §4.3（库/卷/调度/队列/发布）与附录 A（数据库/队列/外部通道/模型/磁盘）不一致；以附录 A 的维度值为准，detail 记录持续时间。连接器三态以 §4.2/AC-12 为准：未配置 / 已配置 / 鉴权失败。

## Decisions

1. **能力注册表**：32 个中文能力名写死为常量与库 CHECK；未注册在接口层 400。
2. **主备纯函数**：只有报错/限流/超时三类切备用；切换写 `switch_reason`；业务失败不切。
3. **MOCK**：无密钥直接返回 `model='mock'`、`cost_cents=0`、结构同真实；不发外部请求。
4. **记录隐私**：只存 `request_digest/response_digest`（SHA-256）与摘要；无完整提示词列、无密钥列。
5. **连续失败**：同能力连续 3 次失败 → 记 `manual` 状态与告警；不无限重试。
6. **只读边界**：诊断与模型台无写入口；记录创建只由调用产生。
7. **版本七位**：`api / web / worker / scheduler / schema / model / content`，唯一；非法位拒绝。
8. **健康快照**：定时追加五维；只追加触发器。

## 数据设计（四张 `plt_` 表，附录 A）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `plt_model_calls` | id / store_id / capability / model / vendor / is_primary / switch_reason / request_digest / response_digest / status / latency_ms / cost_cents / created_at | capability 32 值；非主用时 switch_reason 非空；status 四值；cost_cents ≥0 |
| `plt_connectors` | id / kind / status / capabilities / last_ok_at / last_error | kind 四值唯一；status 三值 |
| `plt_health_snapshots` | id / dimension / value / detail / captured_at | dimension 五值；只追加 |
| `plt_versions` | id / slot / version / updated_at | slot 七值唯一；version 非空 |

索引：调用（store_id, created_at DESC）、（capability, status, created_at）、健康（captured_at DESC）。

## 验收矩阵（D9 §12）

AC-01 32 类；AC-02 主备与原因；AC-03 业务失败不切；AC-04 MOCK；AC-05 连续失败转人工；AC-06 记录隐私；AC-07 按店；AC-08 诊断瘦身；AC-09 跳转卡；AC-10 事件；AC-11 版本七位；AC-12 连接器三态；AC-13 健康五维。

## Migration Plan

1. 迁移 0010 建四张表、约束、索引、健康快照只追加触发器。
2. 旧调用日志无店铺归「未归属」；连接器按 ⑧ 的已配置状态重建。
