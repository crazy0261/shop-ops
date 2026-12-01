# 02 — 指标导入与聚合（列映射可配，缺列进缺口）

**一句话目标：** 换一份列顺序不同的表也能导；缺列写进缺口；重复导入更新不新增。

**Blocked by:** 01 五张 ins_ 表

**对应 D7：** §7.2 `/metrics/import`、§8.2 指标唯一

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b5b_imports.py -q`

**Status:** done

- [x] 列映射可配，列顺序变化不影响导入
- [x] 缺列写入缺列清单/缺口，不静默
- [x] 重复导入更新同（店, 商品, 日）不新增
