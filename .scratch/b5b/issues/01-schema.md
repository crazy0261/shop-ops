# 01 — 五张 ins_ 表（指标唯一、日报唯一）

**一句话目标：** 五张 `ins_` 表按附录 A 建成，同店同商品同日指标唯一、同店同日日报唯一。

**Blocked by:** None — can start immediately

**对应 D7：** §8.1 表清单、§8.2 关键约束、§8.3 索引；字段白名单见教程 07 附录 A

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b5b_schema.py -q`

**Status:** done

- [x] 同店同商品同一天插两条指标被拒；同店同一天日报唯一
- [x] 五个指标列可空；诊断规则码七值、级别三值
- [x] 迁移正向与回滚各跑通一次
