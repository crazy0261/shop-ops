# Tasks

## 1. 六张 `fin_` 表、汇率与成本卡约束

- [x] 1.1 按教程 06 附录 A 建六张表；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5a_schema.py -q`
- [x] 1.2 汇率同日唯一、成本卡（店, 商品, 生效日）唯一、结算单/分录唯一、金额 numeric(12,2)、landed 生成列；验证：同上
- [x] 1.3 对账批次只读；索引齐备；验证：`psql -d shopops -c "\di"`
- [x] 1.4 迁移正向与回滚各跑一次；验证：`alembic downgrade -1 && alembic upgrade head`

## 2. 规则内核 R-01~R-13

- [x] 2.1 R-01 只读、R-02 金额精度、R-03 发生日汇率、R-04 收入口径；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5a_rules.py -q`
- [x] 2.2 R-05 利润公式、R-06 批次成本、R-07 择卡；验证：同上
- [x] 2.3 R-08 匹配、R-09 四类差异、R-10 匹配率；验证：同上
- [x] 2.4 R-11 缺口不估算、R-12 按店隔离、R-13 唯一事实源；验证：同上

## 3. 结算单导入与对账

- [x] 3.1 导入唯一（店, 单号, 周期），重复导入不翻倍；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5a_reconcile.py -q`
- [x] 3.2 对账四类与匹配率；重跑生成新批次，旧批次只读；验证：同上
- [x] 3.3 分录唯一（店, 来源），不提供人工新增；验证：同上

## 4. 利润表计算

- [x] 4.1 实时利润表，不落表；每行返回数值或缺口；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5a_pnl.py -q`
- [x] 4.2 缺汇率/缺成本卡/缺广告 → 数据缺失，利润不完整不给数；验证：同上
- [x] 4.3 溯源：每行带成本卡批次与汇率日期；验证：同上

## 5. 资金台账 finance.html

- [x] 5.1 沙箱条、状态卡 4 张、利润表、成本卡、对账、汇率区 1:1；验证：`cd web && npx playwright test tests/b5a-pages.spec.ts`
- [x] 5.2 只读声明与禁止清单常驻；缺口显示「数据缺失」；四类差异分开；验证：同上
- [x] 5.3 溯源抽屉；页面不计算金额；验证：同上

## 6. 端到端 AC-01~AC-14

- [x] 6.1 AC-01~AC-05 逐条复现；6.2 AC-06~AC-10 逐条复现；6.3 AC-11~AC-14 逐条复现
- [x] 6.4 `openspec validate b5-finance --strict` 通过
