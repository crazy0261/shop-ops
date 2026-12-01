# 01 — 事件与审计（同事务、只追加、审计不含值）

**一句话目标：** 事件与业务同事务落库，失败无残留；审计只记四要素与字段摘要。

**Blocked by:** None — can start immediately

**对应 D10：** §5 R-05/R-06/R-14、§8.2 事件与审计约束

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b6c_events.py -q`

**Status:** done

- [x] 故意让业务失败，事件表无残留；事件不可更新/删除
- [x] 审计只记谁、何时、对象、字段摘要，不含密钥/完整提示词
- [x] 投递状态三值，失败可重放
