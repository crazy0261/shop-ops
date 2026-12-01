# Spec Delta

## Purpose

规定发布工作台与 `app/ui-v0.2/publish.html` 原型的一致性，以及双状态、确认弹窗、漏发与配额来源的展示口径。

## ADDED Requirements

### Requirement: 页面 1:1 照原型

`publish.html` MUST 以 `app/ui-v0.2/publish.html` 为唯一界面蓝本：状态条、能力缺项条、四统计卡、7 天日历、10 列计划表、详情四区块、配额表按原型顺序出现；MUST 复用壳层与 `:root` 色值，MUST NOT 自造组件或另起配色。

#### Scenario: 计划表十列

- **WHEN** 查看计划表
- **THEN** 计划号 / 类型 / 店铺 / 账号 / 排期 / 本地态 / 远端态 / 预检 / 证据 / 操作十列齐全

#### Scenario: 详情四区块

- **WHEN** 打开计划详情
- **THEN** 归属区、预检区、能力缺项区、证据区都在

### Requirement: 双状态与漏发置顶

计划表 MUST 同时显示本地态与远端态两列，MUST NOT 合并。漏发 MUST 置顶并高亮，附原因与「重新排期并发」入口。

#### Scenario: 漏发置顶

- **WHEN** 列表中有漏发计划
- **THEN** 漏发排在最前并高亮，时间未被改动

### Requirement: 确认弹窗强制勾选

确认发布弹窗 MUST 显示店铺、账号、目标时区时间 + 北京时间、内容摘要与强制勾选原文；未勾选时确认按钮 MUST 置灰。页面 MUST NOT 自行判断能否确认发布。

#### Scenario: 未勾选置灰

- **WHEN** 打开确认弹窗但未勾选
- **THEN** 确认按钮禁用，提示勾选已知悉

### Requirement: 配额来源与能力缺项

配额表 MUST 显示平台、账号、店铺配额、账号配额、已用、剩余与来源；来源 MUST 显示「平台返回」或「待补」。能力缺项三条 MUST 常驻、可收起，MUST NOT 隐藏。

#### Scenario: 配额待补

- **WHEN** 平台未返回配额
- **THEN** 来源显示「待补」，不显示 15/8 估算

#### Scenario: 待核对不显示为已发布

- **WHEN** 图文计划为待核对
- **THEN** 页面显示待核对，不显示已发布
