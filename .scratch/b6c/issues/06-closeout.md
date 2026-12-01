# 06 — 全量收口核对

**一句话目标：** 给出表数、接口数、归档清单三项对账结果；AC-01~AC-17 逐条有证据，B0 覆盖项标注。

**Blocked by:** 03 调度、05 任务中心

**对应 D10：** §12 验收标准 AC-01~AC-17、§13 全项目收口

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b6c_closeout.py -q`

**Status:** done

- [x] 表数 / 接口数 / 归档清单三项对账一致
- [x] AC-01~AC-17 逐条通过，B0 覆盖项标注不重复验
- [x] `openspec validate b6-cross --strict` 通过
