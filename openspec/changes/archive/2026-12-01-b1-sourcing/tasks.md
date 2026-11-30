# Tasks

## 1. 八张表、约束与索引

- [ ] 1.1 按教程 01 附录 A 逐列核对 `src_suppliers` / `src_candidates` / `src_import_batches` / `src_categories` / `prd_products` / `prd_field_evidence` / `prd_assets` / `prd_variants`，不增列；验证：`make test-b1-schema`
- [ ] 1.2 补齐 D1 §8.2 约束（候选唯一键、外部编号格式、七态白名单、证据只追加、素材指纹唯一、变体 ≤20）；验证：`make test-db-constraints`
- [ ] 1.3 补齐 D1 §8.3 索引（状态+更新时间、类目+完整度、标题三元组、证据取最新、候选决策、素材指纹）；验证：迁移后 `psql -d shopops -c "\di"` 可见对应索引
- [ ] 1.4 正向迁移与回滚各跑一次；验证：`make db-migrate && cd server && ../.venv/bin/python -m alembic downgrade -1 && ../.venv/bin/python -m alembic upgrade head`

## 2. 规则内核 R-01~R-12

- [ ] 2.1 在 `domains/sourcing/domain/rules.py` 实现 R-01 入池必填、R-02 单批上限、R-03 编号幂等键；验证：`make test-b1-rules`
- [ ] 2.2 实现 R-04 缺失不补值、R-05 供应商五项总分、R-06 置信度基准；验证：`make test-b1-rules`
- [ ] 2.3 实现 R-07 保护字段、R-08 完整度、R-09 就绪度；验证：`make test-b1-rules`
- [ ] 2.4 实现 R-10 素材判重、R-11 变体上限、R-12 证据可回查；验证：`make test-b1-rules`
- [ ] 2.5 确认领域层无框架依赖；验证：`make test-arch`

## 3. 候选池：搜索 / 入池 / 决策

- [ ] 3.1 `GET /sourcing/offers/search` 只读不落库，未连接返回错误而非空列表；验证：搜索前后候选数不变（AC-01）
- [ ] 3.2 `POST /sourcing/offers` ≤50 条、逐条结果、批内去重、跨批幂等；验证：`make test-b1-candidates`
- [ ] 3.3 `PATCH /sourcing/offers/{id}` 五态白名单，已建档不可退回；验证：`make test-b1-candidates`
- [ ] 3.4 `GET /sourcing/offers/{id}` 详情能力缺项显式返回；验证：`make test-b1-candidates`

## 4. 建档：证据 / 素材 / 变体

- [ ] 4.1 `POST /sourcing/offers/{id}/archive` 单事务写档案 + 证据 + 素材 + 变体，返回档案标识与草稿标识；验证：`make test-b1-archive`（AC-05）
- [ ] 4.2 证据只追加，同字段多条取最新；验证：`make test-b1-archive`（AC-06）
- [ ] 4.3 素材挂接授权说明必填、同指纹判重；验证：`make test-b1-archive`（AC-10）
- [ ] 4.4 变体全量替换且超 20 由规则层拒收；验证：`make test-b1-archive`（R-11）

## 5. 导入（允许部分成功）

- [ ] 5.1 `POST /sourcing/imports` 预览只解析不落库；验证：`make test-b1-imports`
- [ ] 5.2 `POST /sourcing/imports/{id}/commit` 部分成功并返回新增/更新/跳过/失败计数；验证：`make test-b1-imports`（AC-11）
- [ ] 5.3 保护字段默认不被覆盖，显式覆盖写事件；验证：`make test-b1-imports`（AC-09）
- [ ] 5.4 原始报文与文件指纹留底；验证：`make test-b1-imports`

## 6. 1688 适配器

- [ ] 6.1 未配置、鉴权失败、限流、空结果四类失败翻译为中文并可区分；验证：`make test-b1-adapter`
- [ ] 6.2 未连接时搜索/详情接口返回 503 与「先连接 1688」提示，不返回假商品；验证：`make test-b1-adapter`

## 7. 三页 1:1、抽屉与验收

- [ ] 7.1 三页引用 `assets/shell.css` / `assets/shell.js` 原型副本，`cmp` 与 `app/ui-v0.2` 一致；验证：`cmp app/ui-v0.2/assets/shell.css web/public/assets/shell.css`
- [ ] 7.2 `products.html` 详情由 `#dEvidence` 右侧抽屉承载，全仓无 `product-detail.html`；验证：`! test -e web/product-detail.html && grep -r product-detail web/src web/vite.config.ts` 无结果
- [ ] 7.3 档案页七页签、八列、底部分页「总行数 + 页码 + 每页条数」；验证：`make test-b1-pages`
- [ ] 7.4 选品台未连接显示引导、不显示假商品；编辑页五分区 + 左侧预览卡；验证：`make test-b1-pages`
- [ ] 7.5 文案与区块顺序按原型逐块核对，色值只来自 `:root`；验证：三页截图与 `app/ui-v0.2` 对应文件逐块比对
- [ ] 7.6 按 D1 §12 逐条跑 AC-01~AC-14 并记录通过/不通过与证据；验证：`make test-b1-schema test-b1-rules test-b1-candidates test-b1-archive test-b1-imports test-b1-adapter test-b1-pages`
- [ ] 7.7 `openspec validate b1-sourcing --strict` 通过；验证：命令输出 `Change 'b1-sourcing' is valid`
