# 01 — 六张 fin_ 表、汇率同日唯一、成本卡按批次唯一

**一句话目标：** 六张 `fin_` 表按附录 A 建成，汇率同日唯一、成本卡唯一、金额定点、对账只读。

**Blocked by:** None — can start immediately

**对应 D6：** §8.1 表清单、§8.2 关键约束、§8.3 索引；字段白名单见教程 06 附录 A

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b5a_schema.py -q`

**Status:** done

- [x] 同一币种同一天插两条汇率被拒；成本卡（店, 商品, 生效日）唯一
- [x] 金额列 numeric(12,2)；落地成本为生成列不可手写
- [x] 对账批次只读；迁移正向与回滚各跑通一次
