# Tasks

## 1. 七张 `cnt_` 表、唯一约束与版权四值

- [x] 1.1 按教程 04 附录 A 建七张表；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b3_schema.py -q`
- [x] 1.2 样本唯一（渠道, 来源标识）、图组资产唯一（图组, 文件）、底图表达式唯一、事件只追加；验证：同上
- [x] 1.3 版权四值白名单；已授权/自有必须有备注；采集目标 ≤5、per_target ≤200；验证：同上
- [x] 1.4 迁移正向与回滚各跑一次；验证：`alembic downgrade -1 && alembic upgrade head`

## 2. 采集与去重内核

- [x] 2.1 R-01 表单边界、R-02 未连小号不可采集、R-03 版权、R-04 不公开字段；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b3_rules.py -q`
- [x] 2.2 R-05 三重去重（≤8 且 ≤2 秒 且 同作者；作者空跳过）；验证：同上
- [x] 2.3 R-06 配额 3、R-07 四类计数、R-08 阈值写死；验证：同上
- [x] 2.4 R-09 封面三态；验证：同上

## 3. 图组链

- [x] 3.1 选底图 2–3 张、R-10 底图一生一次（成功失败都算）；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b3_sets.py -q`
- [x] 3.2 R-11 线程绑定与 stale、R-12 无密钥只占位；验证：同上
- [x] 3.3 R-13 六项 QA + 复核人、R-14 建组门槛；验证：同上
- [x] 3.4 R-15 局部改图（真实父图、≤45%、血缘）；验证：同上
- [x] 3.5 R-16 交接只交草稿、幂等、不占配额；验证：同上

## 4. 视频八段

- [x] 4.1 八段状态推进与事件轨迹；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b3_productions.py -q`
- [x] 4.2 方向三选一、提示词版本、质检 must-fix 清零；验证：同上
- [x] 4.3 回传校验：时长 ±2 秒、短边 ≥540、长边 ≥960、比例、水印三态；验证：同上
- [x] 4.4 返工 ≤2，两次不过置阻断，不可清零；验证：同上

## 5. 三个页面

- [x] 5.1 `collect-ins.html` 1:1：统计卡、四页签、三视图、采集表单；验证：`cd web && npx playwright test tests/b3-pages.spec.ts`
- [x] 5.2 `collect-tiktok.html` 1:1：统计行、chips、四页签、筛选/详情/导入弹窗；验证：同上
- [x] 5.3 `studio.html` 1:1：侧栏九分区、五段、画布、QA 弹层、视频八段；验证：同上
- [x] 5.4 未连接禁用且不造假；四类计数分列；无阈值调整入口；占位不盖章；验证：同上

## 6. 端到端 AC-01~AC-17

- [x] 6.1 AC-01~AC-06 逐条复现（幂等、边界、版权、去重、降级、配额）；验证：测试输出逐条对应
- [x] 6.2 AC-07~AC-12 逐条复现（封面、底图、stale、密钥、QA、改图）；验证：同上
- [x] 6.3 AC-13~AC-17 逐条复现（建组、交接幂等、配额、回传、阻断）；验证：同上
- [x] 6.4 `openspec validate b3-content --strict` 通过；验证：命令输出 `Change 'b3-content' is valid`
