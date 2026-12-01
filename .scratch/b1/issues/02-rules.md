# 02 — 规则内核 R-01~R-12

**一句话目标：** 12 条业务规则落成领域层纯函数，每条有正反用例，可脱离数据库运行。

**Blocked by:** None — can start immediately

**对应 D1：** §5 规则内核 R-01~R-12、§5.1 完整度两坑、§5.2 就绪度冲突

**验收命令：** `make test-b1-rules`

**Status:** ready-for-agent

- [ ] 12 条规则均有正例与反例，测试全绿
- [ ] 领域层不 import fastapi / SQLAlchemy（`make test-arch`）
- [ ] 未选类目完整度返回「待补」，不返回 0
