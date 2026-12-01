# 01 — 四张 prc_ 表、约束与索引

**一句话目标：** 四张 `prc_` 表按附录 A 字段建成，默认卡唯一、判定三值、批次只读，可迁移可回滚。

**Blocked by:** None — can start immediately

**对应 D2：** §8.1 表清单、§8.2 关键约束、§8.3 索引；字段白名单见教程 02 附录 A

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b2_schema.py -q`

**Status:** done

- [x] 四张表存在，列与附录 A 完全一致，金额列为 `numeric(12,2)`
- [x] 同一商品默认成本卡只能有一行（NULLS NOT DISTINCT）；判定只允许 worth / watch / pass
- [x] 迁移正向与回滚各跑通一次
