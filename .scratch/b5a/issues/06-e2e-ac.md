# 06 — 端到端 AC-01~AC-14

**一句话目标：** D6 §12 的 14 条验收逐条有证据，全绿后归档。

**Blocked by:** 05 资金台账

**对应 D6：** §12 验收标准 AC-01~AC-14

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b5a_schema.py tests/test_b5a_rules.py tests/test_b5a_reconcile.py tests/test_b5a_pnl.py -q && cd ../web && npx playwright test tests/b5a-pages.spec.ts`

**Status:** done

- [x] AC-01~AC-05 逐条通过（精度、发生日汇率、缺汇率、收入口径、择卡）
- [x] AC-06~AC-10 逐条通过（无卡、四类、容差、手续费、匹配率）
- [x] AC-11~AC-14 逐条通过（按店、只读、溯源、导出）
