# Spec Delta

## Purpose

规定系统诊断与模型台与原型的一致性，以及诊断只读、模型台纯记录、连接器三态与记录隐私的展示口径。

## ADDED Requirements

### Requirement: 两页 1:1 照原型

`system.html`、`models.html` MUST 以 `app/ui-v0.2/` 下同名文件为唯一界面蓝本：版式、区块顺序、列数、文案与交互 MUST 一致；MUST 复用壳层与 `:root` 色值，MUST NOT 自造组件或另起配色。

#### Scenario: 诊断页结构

- **WHEN** 打开系统诊断
- **THEN** Worker 与模型通道、事件日志、三张跳转卡按原型出现

#### Scenario: 模型台九列

- **WHEN** 查看模型台列表
- **THEN** 时间 / 能力 / 主用模型 / 实际模型 / 是否切备用 / 用量 / 耗时 / 结果 / 店铺九列齐全

### Requirement: 诊断只读、模型台纯记录

诊断页 MUST NOT 提供配置编辑或表行数编辑入口；模型台 MUST NOT 提供「运行一次」「全部各跑一次」。模型配置 MUST 提示在项目配置文件，改完重启。

#### Scenario: 无调试入口

- **WHEN** 打开模型台
- **THEN** 没有运行按钮

### Requirement: 连接器三态与记录隐私

连接器 MUST 分三态显示，鉴权失败 MUST 单列。调用记录与详情 MUST NOT 显示完整提示词或密钥；切备用 MUST 显示原因。

#### Scenario: 鉴权失败可见

- **WHEN** 连接器鉴权失败
- **THEN** 页面单列「鉴权失败」

#### Scenario: 无误切

- **WHEN** 主用业务性失败
- **THEN** 记录显示未切备用
