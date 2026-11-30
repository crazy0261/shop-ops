# AGENTS.md

1. `server/` 是后端、`web/` 是前端、`app/` 是旧系统；`app/` 只读，不许改。
2. `domain` 层不 import `fastapi`、不 import `sqlalchemy`。
3. 未知只能写 `null` 并登记缺口，禁止用 `0`、空串代替。
4. 队列只用库表（租约 + 心跳 + 死信），不引 Redis / Celery。
5. 每条业务规则必须指到域设计里的 `R-nn` 编号，找不到先问我。
6. 时间用 `timestamptz`，金额用整数分。
