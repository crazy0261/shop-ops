# 06 — 端到端 AC-01~AC-12

**一句话目标：** D2 §12 的 12 条验收逐条有证据，全绿后归档。

**Blocked by:** 05 选品定价页

**对应 D2：** §12 验收标准 AC-01~AC-12

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b2_schema.py tests/test_b2_rules.py tests/test_b2_runs.py tests/test_b2_api.py -q && cd ../web && npx playwright test tests/b2-pricing.spec.ts`

**Status:** ready-for-agent

- [ ] AC-01~AC-06 逐条通过（缺采购价、缺市场价、硬门槛、三词、复算、指纹）
- [ ] AC-07~AC-12 逐条通过（批次只读、封顶、供应商独立、按店覆盖、金额精度、导出）
- [ ] `openspec validate b2-pricing --strict` 通过
