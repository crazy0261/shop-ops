# 02 — 规则内核 R-01~R-11

**一句话目标：** 11 条规则落成领域层纯函数，判定顺序固定，不出分与封顶各有用例。

**Blocked by:** None — can start immediately

**对应 D2：** §5 规则内核 R-01~R-11、§5.1 判定顺序、§5.2 两个易错点

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b2_rules.py -q`

**Status:** done

- [x] R-01 缺采购价不出分；R-05 缺计费重不出分；R-04 任一项待补就无部分结论
- [x] R-08 硬门槛优先于总分；R-02 缺市场价封顶 watch；R-09 演示/估算封顶并写原因
- [x] R-03 三词英文值域；R-10 供应商分不入总分；R-11 同输入同指纹
