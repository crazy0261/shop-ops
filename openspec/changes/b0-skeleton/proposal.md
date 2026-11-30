# Proposal

## Why

后续九个域都需要同一套会话、数据库基线与进程入口，但当前仓库只有只读的旧系统 `app/`，没有 `server/` 与 `web/`。B0 先交付一条可启动、可登录、可切店的最小骨架，避免各域各自造会话与建表口径。

## What Changes

- 新建 `server/`：FastAPI 应用，按 `api` / `worker` / `scheduler` 三个角色启动。
- 新建 `web/`：Vite + TypeScript 前端，B0 只有登录页与空工作台。
- 根级 `Makefile`：一条 `make dev` 起三个进程，另提供配置、建表、测试的固定入口。
- 会话：口令登录、查会话、退出、切换当前店铺；除登录外一律校验会话（R-01、R-02）。
- 数据基线：迁移一次建齐 `core_sessions`、`core_events`、`core_tasks`、`core_files`、`core_gaps`、`core_audits` 与 `cfg_stores` 共七张表（D10 §8、D08 §8.1）。
- 统一错误响应：`code / message / hint / trace_id`，错误码按 D10 §7.1。
- 队列最小闭环：worker 用行级租约 + `SKIP LOCKED` 领取任务，同一任务不会被重复领取（R-07）。
- **不做**：九域业务、事件投递与重放、调度业务扫描、文件/加密/缺口/审计行为、任务中心页面、契约生成、任务心跳与回收（留到 B6）。

## Capabilities

### New Capabilities

- `core/session`: 口令登录、会话查询、退出与切换当前店铺。
- `core/data-baseline`: 七张基础表及其迁移基线。
- `core/error-contract`: 全站统一的错误响应结构与错误码。
- `core/runtime`: 环境配置加载与 api/worker/scheduler 三进程启动。
- `core/queue`: 任务的行级租约领取（B0 只做到领取，不做心跳与回收）。
- `web/login`: 登录页、未登录跳转与登录后的空工作台。

### Modified Capabilities

无。本变更为空仓新建，不修改既有规格。

## Impact

- 新增 `server/`、`web/`、`Makefile`、迁移脚本与测试；旧系统 `app/` 只读，不修改。
- 新增 4 条接口：`POST /api/v1/core/session`、`GET /api/v1/core/session`、`DELETE /api/v1/core/session`、`PUT /api/v1/core/session/current-store`。
- 依赖 PostgreSQL；队列只用库表，不引入 Redis / Celery。
- 会话 Cookie 与前端走同源代理，避免跨域 Cookie 失效。
