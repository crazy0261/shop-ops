# Design

## Context

- 见 `proposal.md`。现状：`prc_cost_cards`、`pub_receipts` 已在；`cfg_stores` 在；本域六张 `fin_` 表、9 接口与资金台账尚未建立。
- 原型：`finance.html`（186 行）。
- 文档冲突：附录 A 未列 `batch_no`、`updated_at`；§8.2 的「批次号」与「创建/更新时间」无法落列。以附录 A 白名单为准：成本卡唯一键用（店铺, 商品, 生效日），不增列。

## Goals / Non-Goals

**Goals:** 六表、R-01~R-13、9 接口、实时利润表、四类对账、页面 1:1、AC-01~AC-14。

**Non-Goals:** 提现 / 支付 / 改密码；跨店合并；人工编造分录；利润表落表。

## Decisions

1. **只读域**：接口清单只有查询、导入、对账、汇率补录、成本卡保存；任何资金出账动作不提供。
2. **定点小数**：金额列 `numeric(12,2)`（本域按 D6 R-02，覆盖 AGENTS 整数分口径）；比较用 Decimal 精确相等，0.01 差即不匹配。
3. **发生日汇率**：`fin_entries.fx_rate_used` 固化交易当日汇率；`fin_fx_rates` 唯一（币种对, 日期）。缺当日 → `null` + 缺口，不回退。
4. **收入口径**：结算收入 = 结算单 `net`；ad_gmv 不入收入行。
5. **利润实时算**：不建利润表；按行返回数值或缺口。任一项缺失 → `incomplete=true` 且不给利润。
6. **择卡纯函数**：`select_cost_card(cards, occurred_on)` 取生效日 ≤ 发生日的最晚一张；无卡 → 缺口。
7. **对账纯函数**：先无入账，再金额差（等于手续费归手续费差），再日期差 >1 天；匹配率 = matched/total，<95% 显著提示。
8. **导入/重跑幂等**：结算单唯一（店铺, 单号, 周期）；对账批次只读，重跑新建批次。
9. **分录唯一**（店铺, 来源），由沙箱流水与回执产生，不提供人工新增。

## 数据设计（六张 `fin_` 表，附录 A）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `fin_cost_cards` | id / store_id / product_id / effective_date / purchase / first_leg / packing / landed_cost（派生）/ source / created_at | 唯一（store, product, effective_date）；金额 numeric(12,2)；landed 生成列 |
| `fin_accounts` | id / store_id / currency / purpose / masked_no / status | status 白名单 |
| `fin_settlements` | id / store_id / platform_no / period_start / period_end / currency / gross / fee / refund / net / raw | 唯一（store, platform_no, period_start）；金额 numeric(12,2) |
| `fin_entries` | id / store_id / settlement_id / entry_type / amount / currency / occurred_on / fx_rate_used / source | 唯一（store, source）；金额 numeric(12,2) |
| `fin_reconcile_runs` | id / store_id / period / total_count / matched_count / diff_counts / created_at | 只读触发器；diff_counts 四类键 |
| `fin_fx_rates` | id / base_currency / quote_currency / rate_date / rate / source | 唯一（base, quote, rate_date）；rate numeric(18,8) |

索引：成本卡（store, product, effective_date DESC）、分录（store, occurred_on）、（store, entry_type, settlement_id）、结算单（store, period_start）、汇率唯一。

## 验收矩阵（D6 §12）

AC-01 精度连续重算不变；AC-02 发生日汇率；AC-03 缺汇率数据缺失；AC-04 收入不含 ad_gmv；AC-05 择卡最晚；AC-06 无卡不完整；AC-07 四类差异；AC-08 日期容差 1 天；AC-09 手续费差归类；AC-10 匹配率 95%；AC-11 按店隔离；AC-12 只读；AC-13 溯源；AC-14 导出。

## Risks / Trade-offs

- [附录 A 缺批次号] → 用生效日唯一，批次语义由 created_at/source 表达，不增列。
- [汇率精度] → 汇率 `numeric(18,8)`，金额 `numeric(12,2)`，折算后按两位定点。
- [缺口被 0 掩盖] → 所有缺失返回 null + 缺口类型，页面「数据缺失」。

## Migration Plan

1. 迁移 0007 建六张 `fin_` 表、约束、索引、对账只读触发器。
2. 旧成本卡补「历史批次」；旧对账无明细只迁汇总；汇率重复日期人工裁决。
