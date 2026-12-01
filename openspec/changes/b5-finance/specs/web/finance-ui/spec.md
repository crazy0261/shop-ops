# Spec Delta

## Purpose

规定资金台账与 `app/ui-v0.2/finance.html` 原型的一致性，以及只读声明、缺口行与溯源展示口径。

## ADDED Requirements

### Requirement: 页面 1:1 照原型

`finance.html` MUST 以 `app/ui-v0.2/finance.html` 为唯一界面蓝本：沙箱条、状态卡 4 张、GMV Max 提示、利润表、成本卡、对账、沙箱区、汇率区按原型顺序出现；MUST 复用壳层与 `:root` 色值，MUST NOT 自造组件或另起配色。

#### Scenario: 区块齐全

- **WHEN** 打开资金台账
- **THEN** 沙箱条、4 张状态卡、利润表、成本卡、对账与汇率区都在

### Requirement: 只读声明与禁止清单

页面 MUST 常驻只读声明与禁止清单（无提现 / 支付 / 改密码）；MUST NOT 提供这些入口。

#### Scenario: 禁止清单可见

- **WHEN** 打开页面
- **THEN** 能读到只读声明与三项禁止

### Requirement: 金额与缺口展示

金额 MUST 按定点两位展示；缺失项 MUST 显示「数据缺失」并给缺口类型，MUST NOT 显示 0、上期值或均值。利润不完整时 MUST 不显示利润数字。

#### Scenario: 缺汇率行

- **WHEN** 某行缺发生日汇率
- **THEN** 该行显示「数据缺失」，不显示 0

### Requirement: 溯源与对账四类

利润表每行 MUST 可点开溯源，显示所用成本卡与汇率日期；对账 MUST 分别展示四类差异计数，MUST NOT 合并为「其他」。

#### Scenario: 行可溯源

- **WHEN** 点击利润表某行
- **THEN** 能看到所用成本卡批次与汇率日期

#### Scenario: 四类分开

- **WHEN** 查看对账结果
- **THEN** 手续费差、无入账、金额不一致、日期差 >1 天分开计数
