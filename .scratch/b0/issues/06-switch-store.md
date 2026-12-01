# 06 — 切换店铺

**目标：** 把当前店铺写入会话，只允许切到启用店，失败时保持原店不变。

**验收命令：** `make test-switch-store` —— 通过：pytest 全绿，切店后再查会话店铺已变。

**Blocked by:** 05 — 登录 / 查会话 / 退出。

**接口路径：** `PUT /api/v1/core/session/current-store`。

**Status:** done

- [x] 切到启用店返回 200 且再查会话为新店；停用店 409、不存在 404、缺 `store_id` 400，且原店不变
