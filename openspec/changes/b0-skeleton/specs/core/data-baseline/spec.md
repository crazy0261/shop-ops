# Spec Delta

## Purpose

建立九域共用的七张基础表与迁移基线，保证会话、队列、事件、文件、缺口与审计从一开始就有统一落库位置。

## ADDED Requirements

### Requirement: 空库一次迁移建齐七张表

系统 SHALL 通过迁移在空库创建 `cfg_stores`、`core_sessions`、`core_events`、`core_tasks`、`core_files`、`core_gaps`、`core_audits` 七张表（D10 §8.1、D08 §8.1）。

#### Scenario: 空库执行迁移

- **WHEN** 在空数据库执行全部迁移
- **THEN** `\dt` 中 `core_` 前缀 6 张、`cfg_stores` 1 张，共 7 张，缺一不可
- **THEN** `cfg_stores` 先于引用它的会话、事件、任务、文件表创建

#### Scenario: 重复执行迁移

- **WHEN** 对已迁移数据库再次执行迁移
- **THEN** 命令成功退出，不重复建表、不丢已有数据

### Requirement: 会话表约束

`core_sessions` SHALL 满足：`expires_at` 非空，`token_digest` 唯一，一令牌一会话（D10 §8.2、R-01）。

#### Scenario: 写入无过期时间的会话

- **WHEN** 向 `core_sessions` 插入 `expires_at` 为 `NULL` 的行
- **THEN** 数据库拒绝插入

#### Scenario: 写入重复令牌

- **WHEN** 向 `core_sessions` 插入已存在的 `token_digest`
- **THEN** 数据库拒绝插入

### Requirement: 事件表只追加

`core_events` SHALL 只追加，不允许更新或删除；`delivery_status` 只允许 `pending` / `delivered` / `failed` 三值（D10 §8.2、R-06）。

#### Scenario: 修改或删除事件

- **WHEN** 对已有 `core_events` 行执行 UPDATE 或 DELETE
- **THEN** 数据库拒绝该操作，原行保持不变

#### Scenario: 写入非法投递状态

- **WHEN** 向 `core_events.delivery_status` 写入三值之外的值
- **THEN** 数据库拒绝插入

### Requirement: 任务表状态与回收约束

`core_tasks` SHALL 只允许七种状态 `pending` / `running` / `done` / `failed` / `interrupted` / `cancelled` / `dead`；回收次数 `reclaim_count` 不得超过 3；发布类任务（`kind` 以 `publish.` 开头）的 `max_attempts` 必须为 1，不自动重试（D10 §4.1、§8.2、R-09、R-11）。

#### Scenario: 写入非法任务状态

- **WHEN** 向 `core_tasks.status` 写入七值之外的值
- **THEN** 数据库拒绝插入

#### Scenario: 回收次数超限

- **WHEN** 向 `core_tasks.reclaim_count` 写入大于 3 的值
- **THEN** 数据库拒绝写入；超限任务在行为层进入 `dead`（R-09）

#### Scenario: 发布类任务配置自动重试

- **WHEN** 插入 `kind` 为 `publish.*` 且 `max_attempts` 大于 1 的任务
- **THEN** 数据库拒绝插入（R-11）

### Requirement: 文件指纹唯一

`core_files` SHALL 以 `fingerprint` 唯一约束保证同一文件只存一份（D10 §8.2）。

#### Scenario: 重复文件指纹

- **WHEN** 连续插入两行相同 `fingerprint` 的 `core_files`
- **THEN** 第二行被拒绝，表中只保留一行

### Requirement: 缺口类型三值白名单

`core_gaps` SHALL 只允许 `metric` / `field` / `capability` 三类，并按（类型, 作用域, 对象, 日期）唯一登记，日期为空时按空值判重（D10 §8.2、R-15）。

#### Scenario: 写入第四类缺口

- **WHEN** 向 `core_gaps.kind` 写入三类之外的值
- **THEN** 数据库拒绝插入

#### Scenario: 重复登记同一缺口

- **WHEN** 插入与已有行类型、作用域、对象、日期完全相同的缺口
- **THEN** 数据库拒绝插入，原行不变

### Requirement: 审计表只追加且不含敏感值

`core_audits` SHALL 只追加，且不包含密钥、口令、完整个人信息等敏感值列（D10 §8.2、R-14）。

#### Scenario: 修改或删除审计

- **WHEN** 对已有 `core_audits` 行执行 UPDATE 或 DELETE
- **THEN** 数据库拒绝该操作

#### Scenario: 检查审计列

- **WHEN** 查看 `core_audits` 列定义
- **THEN** 只有操作者类型、动作、对象类型、对象 id、字段摘要、时间等列，没有存放密钥或完整值的列

### Requirement: 店铺表基础约束

`cfg_stores` SHALL 满足：`alias` 忽略大小写全库唯一且长度不超过 12；`country` 非空；`status` 只允许 `enabled` / `disabled`；`is_test` 一旦为真不得被改回假（D08 §8.1、§8.2、R-02）。

#### Scenario: 别名重复或超长

- **WHEN** 插入与已有店铺仅大小写不同的 `alias`，或插入长度超过 12 的 `alias`
- **THEN** 数据库拒绝插入

#### Scenario: 国家为空或状态非法

- **WHEN** 插入 `country` 为空或 `status` 不属于 `enabled` / `disabled`
- **THEN** 数据库拒绝插入

#### Scenario: 清空测试店标记

- **WHEN** 把 `is_test = true` 的店铺改为 `is_test = false`
- **THEN** 数据库拒绝更新
