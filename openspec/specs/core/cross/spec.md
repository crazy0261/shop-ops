# core/cross Specification

## Purpose
补齐 B0 未交付的横切机制：事件与审计、队列执行器、调度、文件、加密与缺口，保证业务变更、异步任务与证据链可解释。

## Requirements

### Requirement: 事件与业务同事务

事件 MUST 与业务变更在同一事务内落库；业务失败 MUST 不留下事件；事件表 MUST 只追加，MUST NOT 更新或删除。投递状态 MUST 为待投 / 已投 / 失败三值，失败 MUST 可重放。

#### Scenario: 业务失败无事件

- **WHEN** 业务事务回滚
- **THEN** 事件表没有残留

#### Scenario: 事件不可改

- **WHEN** 尝试更新或删除事件
- **THEN** 被拒

### Requirement: 审计四要素

审计 MUST 只记谁、何时、动作、对象与字段摘要（`field_digest`）；MUST NOT 记密钥值、完整提示词或完整个人信息。`core_audits` MUST 只追加。

#### Scenario: 审计不含值

- **WHEN** 读取凭据后写审计
- **THEN** 记录只有对象与摘要，没有凭据值

### Requirement: 队列租约、心跳与死信

领取 MUST 用行级租约 + `SKIP LOCKED`；心跳间隔 MUST 为租约 1/3；连续丢失 3 次心跳 MUST 判失联并回收；同一任务回收 MUST 不超过 3 次，超限 MUST 进死信。重试 MUST 指数退避且有上限。「尝试次数」与「回收次数」 MUST 分开计数。

#### Scenario: 并发只领一次

- **WHEN** 两个消费者同时领取
- **THEN** 同一任务只被一个拿到

#### Scenario: 长任务不被误杀

- **WHEN** 长任务按 1/3 间隔持续续租
- **THEN** 未被回收

#### Scenario: 回收三次进死信

- **WHEN** 同一任务连续三次超时回收
- **THEN** 状态为死信，不再自动执行

### Requirement: 发布任务与重启语义

发布类任务失败 MUST 即失败，MUST NOT 自动重试。服务重启后残留的「执行中」任务 MUST 置为「中断」，MUST NOT 自动重跑。

#### Scenario: 发布失败不重试

- **WHEN** 发布任务执行失败
- **THEN** 状态为失败，无自动再次执行

#### Scenario: 重启置中断

- **WHEN** 服务重启时存在运行中任务
- **THEN** 任务变中断，不自动执行

### Requirement: 调度三触发

调度 MUST 每 30 秒扫描到点计划，MUST 幂等（同计划同版本只入队一次）；每日 09:00 MUST 生成日报且同店同日只有一份；启动 MUST 回填与回收，且 MUST 幂等。

#### Scenario: 扫描幂等

- **WHEN** 同计划同版本连续扫描
- **THEN** 只入队一次

#### Scenario: 日报唯一

- **WHEN** 同店同日重复触发日报
- **THEN** 只生成一份

### Requirement: 文件指纹与下载

文件表 MUST 以内容指纹去重；同一文件重复上传 MUST 只占一份；下载 MUST 流式返回，MUST NOT 返回直链。

#### Scenario: 同文件只存一份

- **WHEN** 同一文件上传两次
- **THEN** 指纹唯一，空间只占一份

### Requirement: 加密与主密钥

主密钥 MUST 由环境注入；密文 MUST 入库；掩码 MUST 由后端生成；读取凭据 MUST 留审计。主密钥缺失时服务 MUST 拒绝启动。

#### Scenario: 无主密钥拒绝启动

- **WHEN** 环境未注入主密钥
- **THEN** 服务启动失败并说明

### Requirement: 缺口三分类

缺口 MUST 只有指标缺口、字段待补、能力缺项三类，统一登记；MUST NOT 出现第四类。

#### Scenario: 三类看板一致

- **WHEN** 查看缺口看板
- **THEN** 只有三类，计数一致

### Requirement: 请求处理链顺序

处理链 MUST 按：追踪标识 → 请求体校验 → 会话 → 店铺解析 → 权限 → 幂等键 → 用例与事件 → 事务提交 → 响应 → 审计。缺店铺与无权限同时存在时 MUST 先返回 400。

#### Scenario: 400 优先于 403

- **WHEN** 请求既缺店铺又无权限
- **THEN** 返回 400

### Requirement: 接口范围

接口 MUST 只做 D10 §7.2 中除登录会话外的 7 条：任务列表/详情/重排、事件流、缺口、文件下载、全局提示。MUST NOT 提供新建任务调试入口。

#### Scenario: 无调试入口

- **WHEN** 查看接口清单与任务页
- **THEN** 没有创建任务或「跑一个必失败任务」的入口

### Requirement: B0 已覆盖的验收标注

AC-01（会话）、AC-02（口令失败）、AC-07（基础领取）由 B0 覆盖；AC-14/16/17 的表级约束由 B0 覆盖。本变更 MUST 只验证新增行为，不重复验证上述部分。

#### Scenario: 不重复验

- **WHEN** 执行 AC 验收
- **THEN** B0 已覆盖项标注「B0 已覆盖」，只验新增部分
