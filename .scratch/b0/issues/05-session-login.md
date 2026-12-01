# 05 — 登录 / 查会话 / 退出

**目标：** 用单口令建立、查询与注销会话，错误口令统一失败、未登录一律 401。

**验收命令：** `make test-session` —— 通过：pytest 全绿。

**Blocked by:** 03 — 七张表 + 迁移；04 — 统一报错格式。

**接口路径：** `POST /api/v1/core/session`、`GET /api/v1/core/session`、`DELETE /api/v1/core/session`。

**Status:** done

- [x] 正确口令返回 200 并设置 HttpOnly Cookie；错口令返回 401 `auth.failed`；退出后再查返回 401
