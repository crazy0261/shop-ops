# Spec Delta

## Purpose

让所有接口用同一种错误结构返回机器可判的 code、可读的 message、可空的 hint 与可追踪的 trace_id。

## ADDED Requirements

### Requirement: 统一错误响应结构

系统 SHALL 对所有错误返回 JSON，且至少包含 `code`、`message`、`hint`、`trace_id` 四个字段；`hint` 无补充信息时为 `null`，不得用空串冒充（D10 §7.1、AGENTS.md 第 3 条）。

#### Scenario: 访问不存在的路径

- **WHEN** 请求 `GET /api/v1/not-exists`
- **THEN** 返回 404，响应体为含 `code`、`message`、`hint`、`trace_id` 的 JSON
- **THEN** `code` 为 `http.not_found`，`message` 可读，`hint` 为 `null` 或给出可用路径提示

#### Scenario: 未捕获异常

- **WHEN** 任一接口抛出未捕获异常
- **THEN** 返回 500，`code` 为 `internal.error`，`trace_id` 非空
- **THEN** 响应体不含堆栈、SQL、口令、密钥或内部文件路径

### Requirement: 错误码与 HTTP 状态对应

系统 SHALL 按 D10 §7.1 映射：未登录 401、缺店铺 400、不可做 403、不存在 404、状态不允许 409、限速 429、依赖不可用 503。

#### Scenario: 未登录访问受保护接口

- **WHEN** 无有效会话访问任一受保护接口
- **THEN** 返回 401，`code` 以 `auth.` 开头

#### Scenario: 缺少店铺上下文

- **WHEN** 需要店铺的接口在会话无当前店铺时被调用
- **THEN** 返回 400，`code` 为 `store.required`，`hint` 说明如何补齐店铺上下文（R-03）

#### Scenario: 状态不允许

- **WHEN** 请求对当前状态不允许的操作（例如切到停用店铺）
- **THEN** 返回 409，`code` 说明具体状态冲突

### Requirement: 追踪标识贯穿请求

系统 SHALL 为每个请求生成或沿用 `trace_id`，并在响应头 `X-Trace-Id` 与响应体 `trace_id` 中返回同一个值。

#### Scenario: 请求自带追踪标识

- **WHEN** 请求头携带 `X-Trace-Id: abc-123`
- **THEN** 响应的 `X-Trace-Id` 与响应体 `trace_id` 均为 `abc-123`

#### Scenario: 请求未带追踪标识

- **WHEN** 请求头没有 `X-Trace-Id`
- **THEN** 系统生成一个非空 `trace_id`，并同时写入响应头与响应体

### Requirement: 错误响应不泄露敏感值

系统 SHALL 保证错误响应与日志摘要不包含口令、密钥、完整 Cookie 或完整个人信息（R-14）。

#### Scenario: 登录失败的错误体

- **WHEN** 客户端提交错误口令
- **THEN** 响应体不回显口令，不区分「口令错」与「无此用户」（R-01）
