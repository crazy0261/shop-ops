# 06 — 端到端 AC-01~AC-12

**一句话目标：** D7 §12 的 12 条验收逐条有证据，全绿后归档。

**Blocked by:** 05 经营日报页

**对应 D7：** §12 验收标准 AC-01~AC-12

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b5b_schema.py tests/test_b5b_imports.py tests/test_b5b_rules.py tests/test_b5b_reports.py -q && cd ../web && npx playwright test tests/b5b-pages.spec.ts`

**Status:** done

- [x] AC-01~AC-04 逐条通过（T-1、同口径、基线天数、缺值不补 0）
- [x] AC-05~AC-08 逐条通过（no_data、七规则、溯源、三件事）
- [x] AC-09~AC-12 逐条通过（幂等、回填、按店、归因口径）
