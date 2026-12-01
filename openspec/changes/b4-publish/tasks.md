# Tasks

## 1. 六张 `pub_` 表（双状态分表）与约束

- [x] 1.1 按教程 05 附录 A 建六张表；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b4_schema.py -q`
- [x] 1.2 店铺/账号非空、plan_no 唯一、授权版本唯一、回执/远端/交接一计划一条、状态与渠道白名单；验证：同上
- [x] 1.3 事件只追加；索引齐备；验证：`psql -d shopops -c "\di"`
- [x] 1.4 迁移正向与回滚各跑一次；验证：`alembic downgrade -1 && alembic upgrade head`

## 2. 规则内核 R-01~R-16（授权作废单点）

- [x] 2.1 R-01 归属必填、R-02 一店一国、R-03 计划号、R-04 类型与来源；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b4_rules.py -q`
- [x] 2.2 R-08 确认授权、R-11 四类作废单函数；验证：同上
- [x] 2.3 R-09 配额以平台为准、R-10 冲突保护、R-12 三轨不自动切；验证：同上
- [x] 2.4 R-13 扫描幂等、R-14 漏发只记不补、R-15 已发布不可改、R-16 证据；验证：同上

## 3. 12 项预检与平台预检

- [x] 3.1 本地 12 项固定，2/4/6 为待确认；结果写 `lst_prechecks(target_type='publish')` 并绑版本；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b4_precheck.py -q`
- [x] 3.2 平台预检仅视频，原文原因不改写、有有效期、过期不可沿用；验证：同上
- [x] 3.3 图文固定「无平台预检」，不显示平台通过；验证：同上

## 4. 30 秒扫描与执行器

- [x] 4.1 扫描「已授权且到点」，同计划同版本只取一次；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b4_scanner.py -q`
- [x] 4.2 停服跨排期启动置漏发，时间不改、不占配额、不自动重排；验证：同上
- [x] 4.3 发布失败不自动重试；沙箱 `SBX-*` + simulated；交接单回填必须地址；验证：同上

## 5. 发布工作台 publish.html

- [x] 5.1 状态条、能力缺项条、四统计卡、7 天日历、10 列计划表、详情四区块、配额表 1:1；验证：`cd web && npx playwright test tests/b4-pages.spec.ts`
- [x] 5.2 双状态列分列显示；漏发置顶高亮；确认弹窗强制勾选；验证：同上
- [x] 5.3 配额来源显示「平台返回 / 待补」；能力缺项常驻；页面不做判定；验证：同上
- [x] 5.4 引用原型壳层与 `:root` 色值；验证：`cmp app/ui-v0.2/assets/shell.css web/public/assets/shell.css`

## 6. 端到端 AC-01~AC-18

- [x] 6.1 AC-01~AC-06 逐条复现（归属、12 项、待确认、平台预检、图文不对称、勾选）；验证：测试输出逐条对应
- [x] 6.2 AC-07~AC-12 逐条复现（授权版本、四类作废、只读不作废、扫描幂等、漏发、配额）；验证：同上
- [x] 6.3 AC-13~AC-18 逐条复现（不可改、待核对、三轨、沙箱、回填、配额来源）；验证：同上
- [x] 6.4 `openspec validate b4-publish --strict` 通过；验证：命令输出 `Change 'b4-publish' is valid`
