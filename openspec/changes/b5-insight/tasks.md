# Tasks

## 1. 五张 `ins_` 表、指标唯一、日报唯一

- [x] 1.1 按教程 07 附录 A 建五张表；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5b_schema.py -q`
- [x] 1.2 指标唯一（店, 商品, 日）、日报唯一（店, 日）、缺口唯一、诊断规则七值/级别三值；验证：同上
- [x] 1.3 迁移正向与回滚各跑一次；验证：`alembic downgrade -1 && alembic upgrade head`

## 2. 指标导入与聚合

- [x] 2.1 列映射可配；换列顺序仍可导；缺列进缺口；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5b_imports.py -q`
- [x] 2.2 重复导入更新不新增（店, 商品, 日唯一）；验证：同上

## 3. 同口径基线 + 七条异常规则

- [x] 3.1 同口径集合：T-1 有值商品两侧取交集；缺值天数不进分母；缺值商品两侧排除；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5b_rules.py -q`
- [x] 3.2 三个反例（新上架、基线缺值、断更）都能识别；验证：同上
- [x] 3.3 七条规则码与级别；诊断带当前值/基线值/变化/源行；验证：同上
- [x] 3.4 三件事最多三条、按严重度、不凑数；验证：同上

## 4. 日报生成与启动回填

- [x] 4.1 T-1 固定，当天请求拒绝；no_data 日报正确；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b5b_reports.py -q`
- [x] 4.2 同日重算 UPSERT，只有一份；验证：同上
- [x] 4.3 启动回填最近 3 天幂等，第 4 天不补；验证：同上

## 5. 经营日报 report.html

- [x] 5.1 状态卡 4 张、KPI、对比表、诊断溯源、三件事、商品与缺口、指标明细 1:1；验证：`cd web && npx playwright test tests/b5b-pages.spec.ts`
- [x] 5.2 页面不计算环比；缺失显示「缺失」；no_data 文案；颜色只表达级别；验证：同上
- [x] 5.3 引用原型壳层与 `:root` 色值；验证：`cmp app/ui-v0.2/assets/shell.css web/public/assets/shell.css`

## 6. 端到端 AC-01~AC-12

- [x] 6.1 AC-01~AC-04 逐条复现（T-1、同口径、基线天数、缺值）；验证：测试输出逐条对应
- [x] 6.2 AC-05~AC-08 逐条复现（no_data、七规则、溯源、三件事）；验证：同上
- [x] 6.3 AC-09~AC-12 逐条复现（幂等、回填、按店、归因）；验证：同上
- [x] 6.4 `openspec validate b5-insight --strict` 通过
