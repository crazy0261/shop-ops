# 01 — 四张 plt_ 表 + 32 类能力注册表

**一句话目标：** 四张 `plt_` 表按附录 A 建成，32 类能力、连接器三态、健康五维、版本七位都有白名单。

**Blocked by:** None — can start immediately

**对应 D9：** §8.1 表清单、§8.2 关键约束、§8.3 索引、§5.1 32 类能力；字段白名单见教程 09 附录 A

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b9_schema.py -q`

**Status:** done

- [x] 未注册的任务类型被拒并说明
- [x] 非主用必须写切换原因；健康快照只追加；版本 slot 七值唯一
- [x] 迁移正向与回滚各跑通一次
