# Tasks

## 1. 目录骨架、依赖与 Makefile

- [x] 1.1 建立 `server/` 目录：`app/main.py`、`app/roles/{api,worker,scheduler}`、`app/api`、`app/core`、`app/domains`、`app/shared`、`migrations/`、`tests/`；验证 `find server -name "*.py" | wc -l` 输出 ≥ 11
- [x] 1.2 建立 `web/`：Vite + TypeScript，`src/{shell,ui,pages,api,lib}` 与 `/login`、`/` 两个入口；验证 `cd web && npm run build` 成功
- [x] 1.3 写 `Makefile`，提供 `dev`、`api`、`worker`、`scheduler`、`config-check`、`db-tables`、`test-*`、`smoke-processes`、`test-web-login` 目标；验证 `make -n dev` 能打印启动命令
- [x] 1.4 加依赖固定文件、`.gitignore`、`server/.env.example`；验证 `git status` 不出现 `.env`，且 `app/` 无改动（AGENTS.md 第 1 条）
- [x] 1.5 加架构检查：`app/domains/*/domain` 不 import `fastapi` / `sqlalchemy`；验证 `make test-arch` 通过（AGENTS.md 第 2 条）

## 2. 配置与数据库连接

- [x] 2.1 实现配置加载：`APP_DB_DSN`、`APP_MASTER_KEY`、`APP_PASSWORD`、`APP_SESSION_TTL_HOURS`，缺省会话时长为 12；验证 `make config-check` 输出 `12` 并执行 `select 1`
- [x] 2.2 缺少必填配置时进程非零退出并输出键名与 `config.missing`，不用 0 或空串兜底；验证 `env -u APP_DB_DSN make api` 失败且信息含 `APP_DB_DSN`
- [x] 2.3 接入 Alembic，迁移从 `APP_DB_DSN` 取连接；验证 `cd server && alembic current` 能连库并输出当前版本

## 3. 七张表与迁移

- [x] 3.1 写首个迁移，按 `cfg_stores` → `core_sessions` / `core_events` / `core_tasks` / `core_files` → `core_gaps` / `core_audits` 顺序建表；验证 `make db-tables` 列出 6 张 `core_` + 1 张 `cfg_stores`
- [x] 3.2 落实约束：会话过期非空与令牌唯一、事件只追加与投递三值、任务七态与回收 ≤3、发布类不自动重试、文件指纹唯一、缺口三值与唯一、审计只追加无敏感列、店铺别名唯一与状态二值；验证 `make test-db-constraints` 逐条拒绝非法写入（R-06、R-09、R-11、R-14、R-15、D08 R-02）
- [x] 3.3 迁移可重复执行；验证对已迁移库再次 `alembic upgrade head` 成功且表数仍为 7

## 4. 统一报错格式

- [x] 4.1 实现追踪标识中间件与全局异常处理器，统一输出 `code / message / hint / trace_id`；验证 `make test-errors` 断言 404 与 500 结构
- [x] 4.2 映射 400/401/403/404/409/422/429/503 并按 D10 §7.1 给出 code；验证 `make test-errors` 覆盖未登录、缺店铺、状态不允许三类
- [x] 4.3 错误体与日志不回显口令、密钥、Cookie；验证登录失败测试断言响应不含提交的口令（R-01、R-14）

## 5. 登录、查会话与退出

- [x] 5.1 在 domain 层实现单口令校验与令牌摘要生成（不 import 框架），在 infrastructure 落 `core_sessions`；验证 `make test-arch` 与 `make test-session` 通过
- [x] 5.2 实现 `POST /api/v1/core/session`：正确口令 200 + HttpOnly Cookie，错误口令 401 `auth.failed`，缺口令 422；验证 `make test-session`
- [x] 5.3 实现 `GET /api/v1/core/session` 与过期判断：有会话返回当前店铺（无店为 `null`），无会话 401 `auth.required`，过期 401 `auth.expired`；验证 `make test-session`
- [x] 5.4 实现 `DELETE /api/v1/core/session`：204 并使会话失效，重复退出仍 204；验证 `make test-session`

## 6. 切换店铺

- [x] 6.1 实现 `PUT /api/v1/core/session/current-store`：更新 `core_sessions.store_id`，返回新店铺；验证 `make test-switch-store` 中切店后再查会话店铺已变
- [x] 6.2 覆盖异常分支：不存在 404 `store.not_found`、停用 409 `store.disabled`、缺 `store_id` 400 `store.required`，失败时会话保持原店；验证 `make test-switch-store`
- [x] 6.3 验证幂等：连续两次切同一店铺结果一致、无额外副作用（R-04）；验证测试通过

## 7. 三个进程能起来

- [x] 7.1 实现三个角色入口与 `make dev`：同时启动 api、worker、scheduler 并统一处理退出；验证 `make smoke-processes` 看到三条角色日志且 5 秒内未退出
- [x] 7.2 实现单角色启动 `make api` / `make worker` / `make scheduler`，worker 与 scheduler 不监听 HTTP；验证对应命令只出现一个角色日志
- [x] 7.3 三进程共用同一 `APP_DB_DSN` 与迁移版本；验证启动后 api 的 `GET /api/v1/core/session` 返回 401，worker/scheduler 日志显示同一数据库

## 8. 队列领任务

- [x] 8.1 实现行级租约领取：`pending` → `running`，写 `lease_owner` 与 `lease_until`，使用 `FOR UPDATE SKIP LOCKED`；验证 `make test-queue-claim`
- [x] 8.2 验证两个 worker 并发领取同一任务时只有一个成功，多任务并发无重复 id（R-07）；验证 `make test-queue-claim`
- [x] 8.3 验证空队列 1 秒内返回空结果、不抛异常、不阻塞；验证 `make test-queue-claim`

## 9. 前端登录页与空工作台

- [x] 9.1 实现 `/login` 页面与唯一出网的 `src/api/client.ts`，统一带 Cookie 与错误分类；验证 `make test-web-login` 能看到口令输入与登录按钮
- [x] 9.2 实现登录成功跳 `/` 的空工作台，显示当前店铺别名，无店铺显示「暂无当前店铺」；验证 Playwright 登录后到达 `/` 且无业务区块
- [x] 9.3 实现 401 统一跳 `/login`，页面不自行判断登录态；验证无会话打开 `/` 被重定向
- [x] 9.4 当前店铺只从 `GET /api/v1/core/session` 读取，不写本地存储；验证清空 localStorage 后刷新页面显示不变（D10 §9.4）
- [x] 9.5 配置 Vite `/api` 代理到 8000，使 Cookie 同源；验证 `make dev` 后浏览器登录成功且刷新保持登录
