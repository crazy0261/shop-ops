# Spec Delta

## Purpose

让 worker 通过数据库行级租约领取任务，保证同一任务在任意时刻只被一个消费者持有，为后续队列执行器打底。

## ADDED Requirements

### Requirement: 行级租约领取任务

系统 SHALL 用 `FOR UPDATE SKIP LOCKED` 从 `core_tasks` 领取状态为 `pending` 的任务；领取后任务变为 `running`，并写入 `lease_owner` 与 `lease_until`（R-07）。

#### Scenario: 两个 worker 同时领取一条任务

- **WHEN** `core_tasks` 中只有一条 `pending` 任务，两个 worker 同时发起领取
- **THEN** 恰好一个 worker 拿到该任务，另一个拿到空结果
- **THEN** 该任务状态为 `running`，`lease_owner` 为拿到它的 worker 标识，`lease_until` 晚于当前时间

#### Scenario: 同一 worker 重复领取

- **WHEN** 同一 worker 在租约到期前再次领取
- **THEN** 返回空结果，不会重复拿到同一条任务

### Requirement: 领取不产生重复执行

系统 SHALL 保证多条 `pending` 任务被多个 worker 领取时，每个任务 id 只出现一次（R-07）。

#### Scenario: 多任务并发领取

- **WHEN** 有 10 条 `pending` 任务，2 个 worker 并发循环领取直到为空
- **THEN** 10 条任务全部被领取，且任意任务 id 在两边结果中只出现一次

### Requirement: 空队列立即返回

系统 SHALL 在没有可领取任务时立即返回空结果，不阻塞调用方。

#### Scenario: 队列为空

- **WHEN** `core_tasks` 中没有 `pending` 任务时调用领取
- **THEN** 在 1 秒内返回空结果，不抛异常、不长时间阻塞
