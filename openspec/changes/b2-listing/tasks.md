# Tasks

## 1. 五张 `lst_` 表、约束与索引

- [ ] 1.1 按教程 03 附录 A 建 `lst_listings` / `lst_listing_versions` / `lst_prechecks` / `lst_category_maps` / `lst_queue_items`；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2b_schema.py -q`
- [ ] 1.2 店铺列非空、同店同商品唯一、版本唯一、预检唯一（目标, 版本）、在队唯一、状态白名单、节奏 10/20/30/60；验证：同上
- [ ] 1.3 版本快照只追加；索引齐备；验证：`psql -d shopops -c "\di"`
- [ ] 1.4 迁移正向与回滚各跑一次；验证：`alembic downgrade -1 && alembic upgrade head`

## 2. 规则内核 R-01~R-14 与 22 项预检

- [ ] 2.1 R-01 无店铺不生成、R-02 一店一国、R-03 事实优先、R-04 标题拼装；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2b_rules.py -q`
- [ ] 2.2 R-05 五点与描述、R-06 价格来源、R-07 文案闸门、R-08 属性闸门；验证：同上
- [ ] 2.3 22 项检查定义逐项可跑，第 4 项提醒、第 15 项动态扩展；验证：同上
- [ ] 2.4 R-09 双闸门、R-10 预检汇总（总数按实际项数）、R-11 版本与失效、R-12 放行入队；验证：同上
- [ ] 2.5 R-13 队列节奏与重试上限、R-14 沙箱确定性；验证：同上

## 3. 生成、双闸门与版本失效

- [ ] 3.1 由档案生成草稿：无店铺拒绝、同店同商品复用、属性带来源；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2b_generate.py -q`
- [ ] 3.2 生成与预检各跑一次闸门；被拦草稿可落库不可放行；验证：同上
- [ ] 3.3 字段变更版本 +1，旧预检失效；旧结果放行 409；验证：同上
- [ ] 3.4 放行要求硬错 0；入队复用已有 Listing；验证：同上

## 4. 队列执行器

- [ ] 4.1 SKIP LOCKED + 租约领取，同一条不被两个消费者拿到；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b2b_queue.py -q`
- [ ] 4.2 节奏 10/20/30/60 默认 20；推进前重跑预检，不过则暂停退回继续下一条；验证：同上
- [ ] 4.3 失败不自动重试，人工重试先预检，达上限置失败；验证：同上
- [ ] 4.4 沙箱提交自动在线并生成 `SBX-*` 编号；验证：同上

## 5. 上架台与队列页

- [ ] 5.1 `listing.html` 1:1：七步条、5 KPI、批量条、7 列 Listing 表、操作台面板；验证：`cd web && npx playwright test tests/b2b-pages.spec.ts`
- [ ] 5.2 `queue.html` 1:1：节奏、六态 KPI、队列表、重试入口；验证：同上
- [ ] 5.3 无市场下拉；Readiness 数字来自后端；提醒可见；被拦与失败分开；版本失效可见；验证：同上
- [ ] 5.4 两页引用原型壳层与 `:root` 色值；验证：`cmp app/ui-v0.2/assets/shell.css web/public/assets/shell.css`

## 6. 端到端 AC-01~AC-12

- [ ] 6.1 AC-01~AC-04 逐条复现（一店一国、唯一性、22 项、提醒非硬）；验证：测试输出逐条对应
- [ ] 6.2 AC-05~AC-08 逐条复现（主图边界、版本失效、闸门两次、队列节奏）；验证：同上
- [ ] 6.3 AC-09~AC-12 逐条复现（重试上限、沙箱闭环、状态机、导出）；验证：同上
- [ ] 6.4 `openspec validate b2-listing --strict` 通过；验证：命令输出 `Change 'b2-listing' is valid`
