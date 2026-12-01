# 06 — 端到端 AC-01~AC-17

**一句话目标：** D4 §12 的 17 条验收逐条有证据，全绿后归档。

**Blocked by:** 05 三个页面

**对应 D4：** §12 验收标准 AC-01~AC-17

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b3_schema.py tests/test_b3_rules.py tests/test_b3_sets.py tests/test_b3_productions.py -q && cd ../web && npx playwright test tests/b3-pages.spec.ts`

**Status:** done

- [x] AC-01~AC-06 逐条通过（幂等、边界、版权、三重去重、降级、配额）
- [x] AC-07~AC-12 逐条通过（封面、底图、stale、无密钥、QA、改图）
- [x] AC-13~AC-17 逐条通过（建组、交接幂等、配额、回传、阻断）；validate 通过
