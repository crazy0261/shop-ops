# 02 — 配置与数据库连接

**目标：** 从 `server/.env` 读取必填配置并连上 PostgreSQL，缺配置时明确失败而不是用默认值顶替。

**验收命令：** `make config-check` —— 通过：先输出会话时长 `12`，再输出 `select 1` 的结果 `1`。

**Blocked by:** 01 — 目录骨架 + 依赖 + Makefile。

**接口路径：** 无（启动配置，不新增 HTTP 路由）。

**Status:** done

- [x] 命令输出 `12` 与 `1`；删除 `APP_DB_DSN` 后启动退出码非零且信息含 `config.missing`
