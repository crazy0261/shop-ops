# 09 — 前端登录页 + 空工作台

**目标：** 浏览器打开 `/login` 输入正确口令后进入 `/` 空工作台，未登录访问 `/` 自动跳登录。

**验收命令：** `make test-web-login` —— 通过：Playwright 打开 `/login`，登录后到达 `/`，页面显示当前店铺或「暂无当前店铺」，且无业务区块。

**Blocked by:** 01 — 目录骨架 + 依赖 + Makefile；04 — 统一报错格式；05 — 登录 / 查会话 / 退出。

**接口路径：** `POST /api/v1/core/session`、`GET /api/v1/core/session`；任一接口 401 时跳 `/login`。

**Status:** done

- [x] 正确口令登录进入空工作台；错口令停留登录页并显示后端 `message`；无会话访问 `/` 被重定向
