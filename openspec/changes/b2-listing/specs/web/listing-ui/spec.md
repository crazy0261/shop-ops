# Spec Delta

## Purpose

规定上架台与产品发布队列两页与 `app/ui-v0.2/listing.html`、`queue.html` 原型的一致性，以及预检、版本、闸门与队列状态的展示口径。

## ADDED Requirements

### Requirement: 两页 1:1 照原型

`listing.html` 与 `queue.html` MUST 以 `app/ui-v0.2/` 下同名文件为唯一界面蓝本：版式、区块顺序、列数、文案与交互 MUST 一致；MUST 复用原型的顶栏、左栏与 `assets/shell.css` 的 `:root` 色值，MUST NOT 自造组件或另起配色。

#### Scenario: 上架台区块齐全

- **WHEN** 打开上架台
- **THEN** 依次出现七步流程条、5 张 KPI、批量条、工具栏、7 列 Listing 表与操作台面板

#### Scenario: 队列页六态齐全

- **WHEN** 打开队列页
- **THEN** 六态聚合 KPI、节奏选择、队列表与失败重试入口都在

### Requirement: 一店一国不提供市场选择

页面 MUST NOT 提供目标市场/国家选择器；市场与语言 MUST 由当前店铺带出并只读展示。无店铺时生成按钮 MUST 禁用并提示「先选择店铺：Listing 必须归属一个店铺」。

#### Scenario: 无店铺禁用生成

- **WHEN** 当前没有店铺
- **THEN** 生成草稿按钮禁用，提示先选店铺

### Requirement: 预检结果与提醒可见

Listing 表 MUST 为七列（ID / 商品 / 标题 / 状态 / Readiness / 图 / 更新 / 操作）。Readiness MUST 显示「未跑 / 通过 / 拦住」及「硬错 N · 提醒 N」，数字 MUST 来自后端。第 4 项提醒 MUST 显示，MUST NOT 隐藏。

#### Scenario: 提醒不隐藏

- **WHEN** 预检只有第 4 项未过
- **THEN** 页面显示提醒，仍允许放行

#### Scenario: 被拦与失败分开

- **WHEN** 预检拦住与提交失败同时出现
- **THEN** 页面分别渲染「被拦」与「失败」，修法文案不同

### Requirement: 版本失效可见且页面不判定

任一字段变更后，页面 MUST 显示旧预检失效并要求重新预检；页面 MUST NOT 自行判断能否提交、MUST NOT 自行截断标题并假装合规、MUST NOT 自行计算硬错/提醒数量。

#### Scenario: 改字段后显示失效

- **WHEN** 修改标题并保存
- **THEN** 版本号增加，旧预检标记失效，提交按钮不可用

### Requirement: 操作台与队列交互

操作台面板 MUST 展示预检逐项结果、详情区块与动态按钮（生成 / 预检 / 放行 / 提交 / 暂停 / 恢复 / 同步）。队列页 MUST 展示节奏（10/20/30/60，默认 20）、下一条倒计时、六态徽标与失败重试入口；失败项 MUST 标注「不自动重试」。

#### Scenario: 节奏切换

- **WHEN** 把节奏改为 10 秒
- **THEN** 页面显示 10 秒/条，下一条倒计时按新节奏更新

#### Scenario: 重试需预检

- **WHEN** 对失败项点击重试
- **THEN** 提示会先重跑预检，通过才重新入队
