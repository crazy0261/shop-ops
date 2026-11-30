# Spec Delta

## Purpose

提供单口令登录、会话查询、退出与当前店铺切换，作为所有需要登录的接口的统一入口。

## ADDED Requirements

### Requirement: 口令登录建立会话

系统 SHALL 接受 `POST /api/v1/core/session`，请求体为 `{"password": "<口令>"}`；口令正确时建立会话并写入 `core_sessions`（R-01）。

#### Scenario: 口令正确

- **WHEN** 客户端以正确口令 POST `/api/v1/core/session`
- **THEN** 返回 200，响应体含 `data.current_store`（无店铺时为 `null`），并设置 HttpOnly 会话 Cookie
- **THEN** `core_sessions` 新增一行，`expires_at` 非空，过期时间等于当前时间加配置的会话时长（默认 12 小时）

#### Scenario: 口令错误

- **WHEN** 客户端以错误口令 POST `/api/v1/core/session`
- **THEN** 返回 401，响应体为 `{"code": "auth.failed", "message": "口令不正确", "hint": null, "trace_id": "..."}`
- **THEN** 响应不区分「口令错」与「无此用户」，且不写入 `core_sessions`（R-01）

#### Scenario: 口令缺失

- **WHEN** 请求体没有 `password` 或为空串
- **THEN** 返回 422，`code` 为 `request.invalid`，`hint` 指出「口令不能为空」

### Requirement: 除登录外一律校验会话

系统 SHALL 对除 `POST /api/v1/core/session` 外的会话接口校验会话；未登录或已过期一律返回 401（R-02）。

#### Scenario: 未登录查询会话

- **WHEN** 无 Cookie 或无有效令牌 GET `/api/v1/core/session`
- **THEN** 返回 401，`code` 为 `auth.required`

#### Scenario: 会话已过期

- **WHEN** 携带已过 `expires_at` 的会话 GET `/api/v1/core/session`
- **THEN** 返回 401，`code` 为 `auth.expired`

#### Scenario: 未登录退出或切店

- **WHEN** 无有效会话 DELETE `/api/v1/core/session` 或 PUT `/api/v1/core/session/current-store`
- **THEN** 均返回 401，`code` 为 `auth.required`

### Requirement: 查询当前会话与当前店铺

系统 SHALL 通过 `GET /api/v1/core/session` 返回当前会话状态与当前店铺。

#### Scenario: 已登录查询

- **WHEN** 携带有效会话 GET `/api/v1/core/session`
- **THEN** 返回 200，`data.current_store` 为 `{"id": "<uuid>", "alias": "<别名>"}`，无当前店铺时为 `null`
- **THEN** `data.expires_at` 为会话过期时间

### Requirement: 退出登录

系统 SHALL 通过 `DELETE /api/v1/core/session` 使当前会话失效。

#### Scenario: 有效会话退出

- **WHEN** 携带有效会话 DELETE `/api/v1/core/session`
- **THEN** 返回 204，`core_sessions` 中该会话被删除或立即过期
- **THEN** 同一 Cookie 再 GET `/api/v1/core/session` 返回 401

#### Scenario: 重复退出

- **WHEN** 同一会话连续 DELETE 两次
- **THEN** 第一次 204，第二次仍返回 204，不报 500（R-04 幂等）

### Requirement: 切换当前店铺

系统 SHALL 通过 `PUT /api/v1/core/session/current-store` 把当前店铺写入会话，不写前端本地存储（R-03、R-04）。

#### Scenario: 切到启用店铺

- **WHEN** 携带有效会话 PUT `/api/v1/core/session/current-store`，请求体为 `{"store_id": "<启用店 id>"}`
- **THEN** 返回 200，响应体 `data.current_store` 为新店铺
- **THEN** 随后 GET `/api/v1/core/session` 返回的店铺 id 与别名均为新店铺

#### Scenario: 切到不存在或停用店铺

- **WHEN** `store_id` 在 `cfg_stores` 中不存在
- **THEN** 返回 404，`code` 为 `store.not_found`，会话保持原店铺不变
- **WHEN** `store_id` 对应店铺状态为停用
- **THEN** 返回 409，`code` 为 `store.disabled`，会话保持原店铺不变（D08 §4.1：停用店不出现在选择器）

#### Scenario: 缺少店铺标识

- **WHEN** 请求体没有 `store_id`
- **THEN** 返回 400，`code` 为 `store.required`，`hint` 给出原因（R-03：不猜默认店）

#### Scenario: 重复切换同一店铺

- **WHEN** 同一会话连续两次 PUT 同一个 `store_id`
- **THEN** 两次均返回 200，第二次结果与第一次一致，不产生额外副作用（R-04 幂等）
