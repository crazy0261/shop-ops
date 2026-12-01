# Tasks

## 1. 四张 `prc_` 表、约束与索引

- [ ] 1.1 按教程 02 附录 A 建 `prc_cost_cards` / `prc_market_inputs` / `prc_runs` / `prc_decisions`，金额列 `numeric(12,2)`；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2_schema.py -q`
- [ ] 1.2 默认卡唯一（product_id, store_id）NULLS NOT DISTINCT、市场输入唯一（product_id）、批次指纹唯一（workspace_id, fingerprint）、结论唯一（run_id, product_id）；验证：同上，重复插入断言
- [ ] 1.3 判定 CHECK 只允许 worth / watch / pass；批次权重与指纹不可更新；验证：写入中文判定被拒、更新批次被拒
- [ ] 1.4 索引齐备：结论（批次, 总分倒序）、（批次, 判定）、（商品, 批次倒序）、成本卡（商品, 店铺）唯一；验证：`psql -d shopops -c "\di"` 可见
- [ ] 1.5 迁移正向与回滚各跑一次；验证：`alembic downgrade -1 && alembic upgrade head`

## 2. 规则内核 R-01~R-11

- [ ] 2.1 R-01 缺采购价不出分、R-04 六项成本口径、R-05 计费重；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2_rules.py -q`
- [ ] 2.2 R-06 落地成本 / 保本价 / 安全垫，保本价 ≤0 直接不做；验证：同上
- [ ] 2.3 R-07 三维权重与子项（45/30/25），缺子项记缺数据不按 0；验证：同上
- [ ] 2.4 R-08 阈值与硬门槛（≥70 / 55–70 / <55；毛利率 <25% 或保本价 > 市场价 → pass）；验证：同上
- [ ] 2.5 R-02 缺市场价封顶、R-09 缺失/估算/演示封顶、R-03 三词、R-10 供应商独立分、R-11 指纹复算；验证：同上

## 3. 跑批与输入指纹

- [ ] 3.1 规范 JSON 指纹覆盖成本、重量、尺寸、类目、市场、权重、费率；同输入同指纹、改输入必变；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2_runs.py -q`
- [ ] 3.2 批次头与全部结论单事务写入；单商品失败只写不出分结论，不炸整批；验证：同上
- [ ] 3.3 幂等键含指纹：重复 POST 返回同一批次，不产生第二份排名；验证：同上
- [ ] 3.4 批次只读：旧批次不可改，重跑产生新批次；验证：同上

## 4. 接口 8 条

- [ ] 4.1 `GET/PUT /pricing/costs/{product_id}`：六项 + 汇总，按店覆盖标注，保存即重算；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2_api.py -q`
- [ ] 4.2 `GET/PUT /pricing/market-inputs/{product_id}`：未录入返回 null + 原因，逐项来源；验证：同上
- [ ] 4.3 `POST /pricing/runs`、`GET /pricing/runs/{id}`、`GET /pricing/decisions/{product_id}`：分页、筛选、六项明细；验证：同上
- [ ] 4.4 `GET /pricing/rates`：透传 ⑥ 汇率，不可用返回 503；验证：同上

## 5. 选品定价页 `pricing.html`

- [ ] 5.1 页面引用原型壳层与 `:root` 色值，区块顺序 1:1：页头 → 三规则卡 → 5 KPI → 批次条 → 质量提示 → 排名卡 → 选品卡抽屉；验证：`cmp app/ui-v0.2/assets/shell.css web/public/assets/shell.css`
- [ ] 5.2 排名表九列、结论筛选、搜索、总分下限、只看缺数据、重置；验证：`cd web && npx playwright test tests/b2-pricing.spec.ts`
- [ ] 5.3 选品卡四区块（六项成本 / 汇总 / 三维 / 供应商五项 / 市场输入）与后端免责声明；验证：同上
- [ ] 5.4 判定 worth/watch/pass → 值得做/观察/不做；页面不自算分数、不把不出分画成 0 分；验证：同上
- [ ] 5.5 导出 CSV 文件名 `W5v2_选品排名_<工作区>_<时间戳>.csv`，列与页面一致并含批次与指纹；验证：同上

## 6. 端到端 AC-01~AC-12

- [ ] 6.1 AC-01~AC-04 逐条复现（缺采购价、缺市场价、硬门槛、三词值域）；验证：测试输出逐条对应
- [ ] 6.2 AC-05~AC-08 逐条复现（复算、指纹、批次只读、演示封顶）；验证：同上
- [ ] 6.3 AC-09~AC-12 逐条复现（供应商独立、按店覆盖、金额精度、导出）；验证：同上
- [ ] 6.4 `openspec validate b2-pricing --strict` 通过；验证：命令输出 `Change 'b2-pricing' is valid`
