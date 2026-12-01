# 07 — 三个进程能起来

**目标：** 一条命令同时启动 api、worker、scheduler，三者都存活且共用同一数据库。

**验收命令：** `make smoke-processes` —— 通过：看到 `api`、`worker`、`scheduler` 三条角色日志，5 秒内均未退出，命令以 0 结束。

**Blocked by:** 02 — 配置与数据库连接；05 — 登录 / 查会话 / 退出。

**接口路径：** `GET /api/v1/core/session`（仅作就绪探测，无会话返回 401 即服务已起）。

**Status:** done

- [x] 三进程同时存活；api 在 8000 返回 401；worker 与 scheduler 不监听 HTTP 端口
