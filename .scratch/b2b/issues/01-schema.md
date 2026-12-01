# 01 — 五张 lst_ 表、约束与索引

**一句话目标：** 五张 `lst_` 表按附录 A 字段建成，店铺列非空、版本/预检/在队唯一，可迁移可回滚。

**Blocked by:** None — can start immediately

**对应 D3：** §8.1 表清单、§8.2 关键约束、§8.3 索引；字段白名单见教程 03 附录 A

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b2b_schema.py -q`

**Status:** done

- [x] 五张表存在，列与附录 A 一致；店铺列非空
- [x] 同店同商品唯一、版本唯一、预检唯一、在队唯一、状态白名单、节奏 10/20/30/60
- [x] 迁移正向与回滚各跑通一次
