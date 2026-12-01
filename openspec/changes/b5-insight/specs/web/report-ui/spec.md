# Spec Delta

## Purpose

规定经营日报与 `app/ui-v0.2/report.html` 原型的一致性，以及环比、缺失、诊断与三件事的展示口径。

## ADDED Requirements

### Requirement: 页面 1:1 照原型

`report.html` MUST 以 `app/ui-v0.2/report.html` 为唯一界面蓝本：沙箱条、状态卡 4 张、GMV Max 提示、T-1 日报、诊断与溯源、今日三件事、商品与缺口、指标明细按原型顺序出现；MUST 复用壳层与 `:root` 色值，MUST NOT 自造组件或另起配色。

#### Scenario: 区块齐全

- **WHEN** 打开经营日报
- **THEN** 4 张状态卡、KPI 卡、对比表、诊断表、三件事与缺口区都在

### Requirement: 页面不计算环比

环比、基线天数与诊断 MUST 全部来自后端；页面 MUST NOT 自行计算环比或改写判定。对比表 MUST 显示指标 / T-1 / 前 7 日均值 / 变化 / 基线天数。

#### Scenario: 不本地算环比

- **WHEN** 查看对比表
- **THEN** 数值与接口返回一致，页面不做算术

### Requirement: 缺失与无数据展示

null MUST 显示「缺失」，MUST NOT 显示 0 或 `-`；no_data MUST 显示 no_data 文案，MUST NOT 给占位图表。颜色 MUST 只表达异常级别，MUST NOT 用「涨=好」着色。

#### Scenario: 缺失显示

- **WHEN** 某指标为 null
- **THEN** 页面显示「缺失」，不显示 0

### Requirement: 诊断溯源与三件事

每条诊断 MUST 可展开查看指标、当前值、基线值、变化与源行；今日三件事 MUST 最多三条、按严重度排序，不足三条不补。

#### Scenario: 溯源展开

- **WHEN** 展开一条诊断
- **THEN** 可见当前行与基线行及源行标识

#### Scenario: 三件事不凑数

- **WHEN** 只有一条异常
- **THEN** 页面只显示一条动作
