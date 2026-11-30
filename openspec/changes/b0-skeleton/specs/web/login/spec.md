# Spec Delta

## Purpose

提供可实际进入的登录页与登录后的空工作台，让 B0 有一条从浏览器到会话接口的完整闭环。

## ADDED Requirements

### Requirement: 登录页可达

前端 SHALL 提供 `/login` 入口；未登录时打开 `/login` 只显示口令输入与提交按钮，不显示业务工作台内容。

#### Scenario: 未登录打开登录页

- **WHEN** 浏览器在无会话时打开 `/login`
- **THEN** 页面渲染口令输入框与登录按钮
- **THEN** 页面不含商品、发布、资金等业务区块

### Requirement: 口令登录进入空工作台

前端 SHALL 在口令正确后跳转到 `/`，并显示只含壳层与当前店铺信息的空工作台。

#### Scenario: 正确口令登录

- **WHEN** 在 `/login` 输入正确口令并提交
- **THEN** 请求 `POST /api/v1/core/session` 成功，浏览器跳转到 `/`
- **THEN** `/` 显示空工作台与当前店铺别名；无当前店铺时显示 `null` 语义的「暂无当前店铺」，不显示 0 或空串

#### Scenario: 错误口令登录

- **WHEN** 在 `/login` 输入错误口令并提交
- **THEN** 停留在 `/login`，显示后端返回的 `message`
- **THEN** 不跳转、不把错误口令写入本地存储

### Requirement: 未登录访问工作台跳登录

前端 SHALL 以后端 401 为准处理登录态，不在页面内自行判断「有没有登录」（R-02、D10 §9.4）。

#### Scenario: 直接打开首页

- **WHEN** 无会话时打开 `/`
- **THEN** 页面跳转到 `/login`，不闪现业务数据

#### Scenario: 任意接口返回 401

- **WHEN** 工作台内任一接口返回 401
- **THEN** 前端跳转到 `/login`，不继续展示旧页面数据

### Requirement: 当前店铺只以会话为准

前端 SHALL 从 `GET /api/v1/core/session` 读取当前店铺，不把当前店铺写入本地存储作为事实来源（D10 §9.4）。

#### Scenario: 刷新页面

- **WHEN** 已登录用户在 `/` 刷新页面
- **THEN** 页面重新调用 `GET /api/v1/core/session`，显示的当前店铺与接口返回一致

#### Scenario: 清空本地存储

- **WHEN** 清空浏览器本地存储后刷新 `/`
- **THEN** 登录态与当前店铺仍由会话 Cookie 与接口决定，页面显示不变
