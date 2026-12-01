# 01 — 六张 pub_ 表（双状态分表）+ 约束

**一句话目标：** 六张 `pub_` 表按附录 A 建成，本地态与远端态分表，店铺账号非空，事件只追加。

**Blocked by:** None — can start immediately

**对应 D5：** §8.1 表清单、§8.2 关键约束、§8.3 索引；字段白名单见教程 05 附录 A

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b4_schema.py -q`

**Status:** done

- [x] 六张表存在，列与附录 A 一致；本地态与远端态各占一列 / 一表，不混
- [x] 店铺、账号非空；plan_no 唯一；回执/远端/交接一计划一条；状态与渠道白名单
- [x] 事件只追加；迁移正向与回滚各跑通一次
