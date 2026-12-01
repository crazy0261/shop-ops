# 06 — 端到端 AC-01~AC-18

**一句话目标：** D5 §12 的 18 条验收逐条有证据，全绿后归档。

**Blocked by:** 05 发布工作台

**对应 D5：** §12 验收标准 AC-01~AC-18

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b4_schema.py tests/test_b4_rules.py tests/test_b4_precheck.py tests/test_b4_scanner.py -q && cd ../web && npx playwright test tests/b4-pages.spec.ts`

**Status:** done

- [x] AC-01~AC-06 逐条通过（归属、12 项、待确认、平台预检、图文、勾选）
- [x] AC-07~AC-12 逐条通过（授权版本、四类作废、只读不作废、扫描幂等、漏发、配额）
- [x] AC-13~AC-18 逐条通过（不可改、待核对、三轨、沙箱、回填、配额来源）
