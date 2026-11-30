# Design

## Context

仓库当前只有只读的旧系统 `app/`，`server/` 与 `web/` 均为空。B0 要在不碰旧系统的前提下建立新栈骨架，并遵守根级 `AGENTS.md` 六条：旧系统只读、domain 层不依赖框架、未知写 `null`、队列只用库表、业务规则指到 R-nn、时间用 `timestamptz`、金额用整数分。

上游依据：D10 §4.1（任务七态）、§4.3（会话生命周期）、§7.1/§7.2（接口与错误码）、§8（七张表中的六张 `core_`）；D08 §4.1（店铺三态）、§8.1（`cfg_stores`）。本设计不重复这些内容，只说明落地方式。

## Goals / Non-Goals

**Goals:**

- 一条 `make dev` 同时起 api、worker、scheduler 三个进程。
- 七张表一次迁移建齐，关键约束在数据库层生效。
- 会话四条接口（登录、查询、退出、切店）可被真实调用。
- worker 能按行级租约领取任务，且同一任务不会重复领取。
- 浏览器可从 `/login` 登录并进入空工作台。

**Non-Goals:**

- 不做九域业务、事件投递、调度业务扫描、心跳与回收、任务中心页面、契约生成。
- 不引入 Redis / Celery / 消息中间件。
- 不建立用户、角色与权限体系；登录只有单口令（R-01）。

## Decisions

### 1. 后端技术栈与目录

采用 FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL；目录按方案-02 §13：`server/app/main.py` 按角色分发，`app/roles/{api,worker,scheduler}` 为三个入口，`app/api` 放依赖与错误包装，`app/core` 放会话与队列机制，`app/domains` 预留九域，`app/shared` 放时间与三值工具，`migrations/` 为迁移唯一来源。

选择理由：与方案-02 的包结构和依赖校验一致；Alembic 满足「迁移唯一来源」。未选 Django：其 ORM 与路由风格会把领域层绑死在框架上，违反 AGENTS.md 第 2 条。

### 2. 会话令牌与 Cookie

登录口令从 `APP_PASSWORD` 读取，用常量时间比较。成功后生成 32 字节随机令牌，数据库只存 SHA-256 摘要到 `core_sessions.token_digest`，Cookie 名为 `shopops_session`，`HttpOnly`、`SameSite=Lax`、`Path=/`，有效期默认 12 小时（`APP_SESSION_TTL_HOURS`）。退出删除该行；过期由 `expires_at` 判定。一个令牌一行，`token_digest` 唯一。

选择理由：不落明文令牌；无用户表即可满足 R-01；HttpOnly 避免前端脚本读取令牌。未选 JWT：注销需要额外黑名单，反而多一张表。

### 3. 当前店铺写入会话

登录时当前店铺取「启用店按创建时间第一条」，无启用店则为 `null`（D08 §8.3 的默认店口径）。`PUT /api/v1/core/session/current-store` 直接更新 `core_sessions.store_id`；停用店拒绝（409），不存在拒绝（404），缺 `store_id` 返回 400（R-03）。前端不把当前店铺写入本地存储（D10 §9.4）。

选择理由：当前店铺的唯一事实来源在会话，页面刷新与多标签一致。未选本地存储：会与后端会话脱节。

### 4. 七张表与迁移顺序

Alembic 首个迁移按 `cfg_stores` → `core_sessions` / `core_events` / `core_tasks` / `core_files` → `core_gaps` / `core_audits` 的顺序建表，避免外键顺序错误。主键用 UUID，时间列一律 `timestamptz`。关键约束：

- `core_sessions`：`expires_at NOT NULL`，`token_digest UNIQUE`。
- `core_events`：只追加，`delivery_status` 三值；用触发器拒绝 UPDATE/DELETE（R-06）。
- `core_tasks`：状态七值白名单；`reclaim_count <= 3`；`publish.*` 的 `max_attempts = 1`（R-09、R-11）。
- `core_files`：`fingerprint UNIQUE`。
- `core_gaps`：`kind` 三值；按（类型, 作用域, 对象, 日期）唯一，空日期用表达式唯一索引判重（R-15）。
- `core_audits`：只追加，无敏感值列；触发器拒绝 UPDATE/DELETE（R-14）。
- `cfg_stores`：`alias` 忽略大小写唯一且长度 ≤12；`country` 非空；`status` 二值；`is_test` 不可由真改假（D08 R-02）。

选择理由：把 §8.2 的约束尽量下沉到数据库，应用层漏判时仍有兜底。未选只在应用层校验：多进程并发时无法保证唯一与只追加。

### 5. 统一错误包装与追踪标识

请求进入时生成或沿用 `X-Trace-Id`，写入请求上下文；异常处理器统一输出 `{code, message, hint, trace_id}`，响应头带同一个 `X-Trace-Id`。已知异常映射到 D10 §7.1 的状态码；未知异常统一 500 `internal.error`，不回显堆栈。登录失败统一为 401 `auth.failed`，不区分口令错与用户不存在（R-01）。

选择理由：前端只需一套错误分类；追踪标识是用户描述与后端日志的唯一对账线索。未选各接口自定义错误体：前端无法稳定分类。

### 6. 队列领取只做最小闭环

worker 用 `SELECT ... FROM core_tasks WHERE status = 'pending' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1` 领取，更新为 `running` 并写 `lease_owner`、`lease_until`。B0 不做心跳续租、回收与死信推进，这些属于 B6；表上先保留 `heartbeat_at`、`reclaim_count` 等列，避免 B6 重建表。

选择理由：R-07 要求领取不重复；`SKIP LOCKED` 是 PostgreSQL 原生能力，不需要 Redis。未选中间件队列：违反 AGENTS.md 第 4 条。

### 7. 三进程与 Makefile

三个角色各自有入口：`python -m app.roles.api`、`python -m app.roles.worker`、`python -m app.roles.scheduler`。`make dev` 用 shell 后台进程同时启动三者并 `wait`，捕获 INT/TERM 统一退出；`make api` / `make worker` / `make scheduler` 只起单角色。配置从 `server/.env` 读取，缺 `APP_DB_DSN`、`APP_MASTER_KEY`、`APP_PASSWORD` 时直接报 `config.missing` 并退出，不用 0 或空串兜底。

选择理由：单仓三入口与方案-02 §13 一致；Makefile 是教程约定的固定验收入口，避免每次手拼命令。

### 8. 前端结构与登录闭环

`web/` 使用 Vite + TypeScript，B0 只有 `/login` 与 `/` 两个入口。`src/api/client.ts` 是唯一出网点，统一带 Cookie 与错误分类；`src/shell` 管理登录态与当前店铺；`src/pages/login` 只组装表单。Vite 把 `/api` 代理到 `http://127.0.0.1:8000`，使 Cookie 同源。401 统一跳 `/login`，页面不自行判断登录态。

选择理由：与方案-02 §6 的五层结构一致；同源代理避免跨域 Cookie。未选第三方 UI 组件库：ADR-0015 明确不用。

### 9. 验收命令固定在 Makefile

每张票的验收命令都是 Makefile 目标，避免随文件路径漂移：

- `make config-check`：打印 `12` 并执行 `select 1`。
- `make db-tables`：列出七张表。
- `make test-errors`：断言 404/500 错误体与 trace_id。
- `make test-session` / `make test-switch-store` / `make test-queue-claim`。
- `make smoke-processes`：起三进程、检查存活与端口后清理。
- `make test-web-login`：Playwright 打开 `/login`，登录后到达 `/`。

## Risks / Trade-offs

- [PostgreSQL 未启动导致迁移与测试全红] → `make config-check` 先做连接探测，失败时提示启动命令。
- [触发器实现只追加会拖慢测试清理] → 测试用独立事务回滚或专用清理函数；生产保留触发器。
- [Playwright 增加前端依赖体积] → 只保留一个登录冒烟用例，不引入完整 E2E 套件。
- [B0 领取不做回收，任务可能长期停在 `running`] → B0 只用于验证租约不重复；回收与死信在 B6 补齐，表中列已预留。
- [默认店铺取第一条启用可能与未来业务口径变化] → 口径来自 D08 §8.3；若后续改为不自动选店，只需改登录用例，不动表结构。

## Migration Plan

1. 在空库执行 `alembic upgrade head`，一次建齐七张表。
2. 本地回滚用 `alembic downgrade base`；B0 无生产数据迁移。
3. `.env` 由 `server/.env.example` 复制填写，`.env` 不入库。
4. 回滚代码时保留数据库：新代码只读七张表，旧系统 `app/` 不受影响。

## Open Questions

无。登录口令来源已定为 `APP_PASSWORD`；若后续要改口令来源，只影响配置读取，不改接口与表结构。
