# Design

## Context

- 见 `proposal.md`。现状：`fin_entries` 已到位；本域五张 `ins_` 表与日报页尚未建立。
- 原型：`report.html`（182 行）。
- 附录 A 的 `ins_gaps` 无商品列，唯一键用（店, 日期, 类型）；日报状态用 `generated / recalculated / no_data` 三值。

## Goals / Non-Goals

**Goals:** 五表、T-1 口径、同口径基线、七条异常、日报生成/回填、9 接口、页面 1:1、AC-01~AC-12。

**Non-Goals:** 当天数据、跨店合并、把缺失补 0/上期/均值、把 ad_gmv 计入收入。

## Decisions

1. **T-1 固定**：生成接口只接受 `date = today - 1`；当天请求 422 拒绝。
2. **同口径基线纯函数**：先取 T-1 有值商品集合 S；基线只用 S ∩ 基线期有值商品；逐商品只取有值天；均值 = 值和 ÷ 有效天数；元信息记录窗口天数、有效天数、商品数。
3. **缺失显式**：指标列可空；缺口写 `ins_gaps`；接口 null + kind，页面「缺失」。
4. **七条规则码固定**：`gmv_drop / refund_high / spend_no_orders / views_drop / metric_missing / gmv_spike / no_data`，级别 `high / medium / low`。
5. **诊断只给方向**：advice 不允许承诺式语句；每条带 metric/current/baseline/delta/source_row。
6. **三件事**：最多 3 条、按级别排序、不足不补；常规动作标记。
7. **日报唯一**：（store, report_date）唯一；重算 UPSERT 覆盖同日；`status` 记录 generated/recalculated/no_data。
8. **回填**：启动回填最近 3 天，按日期幂等；第 4 天不自动补。
9. **金额**：指标金额 `numeric(12,2)`（观测值，非账本）；ad_gmv 单列，不计入收入。
10. **店铺求和**：优先平台店铺总数；商品求和用于归因，差额进缺口，不静默替代。

## 数据设计（五张 `ins_` 表，附录 A）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `ins_metric_imports` | id / store_id / filename / mapping_version / rows / missing_columns / created_at | rows ≥0；missing_columns 数组 |
| `ins_metrics` | id / store_id / product_id / stat_date / gmv / orders / ad_gmv / ad_spend / visitors / source_row | 唯一（store, product, stat_date）；五个指标可空 |
| `ins_reports` | id / store_id / report_date / baseline_meta / status / created_at | 唯一（store, report_date）；status 三值；no_data 外 baseline_meta 非空 |
| `ins_diagnostics` | id / report_id / rule_code / level / metric / current_value / baseline_value / delta / source_row / advice | rule_code 七值、level 三值 |
| `ins_gaps` | id / store_id / report_date / kind / detail | 唯一（store, report_date, kind） |

索引：指标（store, stat_date, product）、（store, product, stat_date DESC）；日报（store, report_date DESC）；缺口（store, report_date）。

## 验收矩阵（D7 §12）

AC-01 当天拒绝；AC-02 同口径 8 个商品；AC-03 基线天数 5；AC-04 缺值显示缺失且不 −100%；AC-05 no_data；AC-06 七条规则；AC-07 溯源；AC-08 三件事不凑数；AC-09 同日幂等；AC-10 回填 3 天；AC-11 按店；AC-12 ad_gmv 不入收入。

## Risks / Trade-offs

- [商品集合变化造成假下滑] → 纯函数 + 三个反例测试。
- [缺值被 0 掩盖] → 列可空 + 缺口 + 页面缺失。
- [三件事凑数] → 最多三条，不足即少给。

## Migration Plan

1. 迁移 0008 建五张 `ins_` 表、约束与索引。
2. 旧指标补 0 的行标「历史补 0」；旧日报无基线元信息标「元信息缺失」；旧诊断映射七条规则码，映射不上标「旧规则」。
