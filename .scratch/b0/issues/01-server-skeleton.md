# 01 — 目录骨架 + 依赖 + Makefile

**目标：** 建出 `server/` 与 `web/` 的最小可构建骨架，并提供后续各票共用的 Makefile 验收入口。

**验收命令：** `make verify-skeleton` —— 通过：输出 `server_py>=11` 与 `web_build=ok`。

**Blocked by:** None — 可以立即开始。

**接口路径：** 无（基础设施，不新增 HTTP 路由）。

**Status:** done

- [x] 命令输出 `server_py>=11` 且 `web_build=ok`
