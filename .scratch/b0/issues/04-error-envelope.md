# 04 — 统一报错格式

**目标：** 所有错误统一返回 `code / message / hint / trace_id`，未知路径与未捕获异常也有稳定结构且不泄露敏感值。

**验收命令：** `make test-errors` —— 通过：pytest 全绿。

**Blocked by:** 01 — 目录骨架 + 依赖 + Makefile。

**接口路径：** 无新增路由；作用于 `/api/v1/*` 全部接口的错误响应。

**Status:** done

- [x] 访问不存在路径返回 404 且含四字段；未捕获异常返回 500 `internal.error`、`trace_id` 非空、无堆栈
