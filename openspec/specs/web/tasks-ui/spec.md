# web/tasks-ui Specification

## Purpose
规定任务中心与 `app/ui-v0.2/tasks.html` 原型的一致性，以及六态列表、三类缺口与重排展示口径。

## Requirements

### Requirement: 页面 1:1 照原型

`tasks.html` MUST 以原型为唯一蓝本：版式、区块顺序、列数、文案与交互一致；MUST 复用壳层与 `:root` 色值。

#### Scenario: 结构一致

- **WHEN** 打开任务中心
- **THEN** 任务列表、状态筛选、缺口区与详情按原型出现

### Requirement: 六态与三类缺口

任务列表 MUST 支持六态筛选（排队 / 执行中 / 成功 / 失败 / 死信 / 中断）；缺口 MUST 只分三类并可分别筛选。

#### Scenario: 三类缺口

- **WHEN** 查看缺口区
- **THEN** 只有指标缺口 / 字段待补 / 能力缺项三类

### Requirement: 重排与无调试入口

失败与中断任务 MUST 可人工重排；页面 MUST NOT 提供新建任务或「跑一个必失败任务」的调试入口。

#### Scenario: 无新建任务

- **WHEN** 查看任务页
- **THEN** 没有新建任务按钮
