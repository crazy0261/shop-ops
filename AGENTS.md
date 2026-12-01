# AGENTS.md

1. `server/` 是后端、`web/` 是前端，二者只读，不许改；`docs/ui-v0.2` 是界面蓝本，只读。
2. `domain` 层不 import `fastapi`、不 import `sqlalchemy`。
3. 未知只能写 `null` 并登记缺口，禁止用 `0`、空串代替。
4. 队列只用库表（租约 + 心跳 + 死信），不引 Redis / Celery。
5. 每条业务规则必须指到域设计里的 `R-nn` 编号，找不到先问我。
6. 时间用 `timestamptz`，金额用整数分（② 选品定价域按 D2 用 `numeric(12,2)`，以域设计为准）。
7. 所有页面 1:1 照 `docs/ui-v0.2` 对应文件：版式、区块顺序、文案、交互都不改，不自造组件，
   不重绘配色，色值只取 `assets/shell.css` 的 `:root`；改完逐块比一遍。
