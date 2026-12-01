# 06 — 端到端 AC-01~AC-12

**一句话目标：** D3 §12 的 12 条验收逐条有证据，全绿后归档。

**Blocked by:** 05 上架台与队列页

**对应 D3：** §12 验收标准 AC-01~AC-12

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b2b_schema.py tests/test_b2b_rules.py tests/test_b2b_generate.py tests/test_b2b_queue.py -q && cd ../web && npx playwright test tests/b2b-pages.spec.ts`

**Status:** done

- [x] AC-01~AC-06 逐条通过（一店一国、唯一性、22 项、提醒、主图边界、版本失效）
- [x] AC-07~AC-12 逐条通过（闸门两次、队列节奏、重试上限、沙箱、状态机、导出）
- [x] `openspec validate b2-listing --strict` 通过
