# Tasks

## 1. 四张 plt_ 表 + 32 类能力注册表

- [x] 1.1 按教程 09 附录 A 建四张表；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b9_schema.py -q`
- [x] 1.2 能力 32 值白名单；连接器 kind 四值/status 三值；健康维度五值；版本 slot 七值；验证：同上
- [x] 1.3 非主用必须写切换原因；健康快照只追加；迁移正向回滚；验证：同上

## 2. 模型网关（主备 + MOCK）

- [x] 2.1 仅报错/限流/超时切备用，记录原因；业务失败不切；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b9_gateway.py -q`
- [x] 2.2 无密钥返回 mock、费用 0、结构一致；验证：同上
- [x] 2.3 同能力连续 3 次失败转人工；验证：同上

## 3. 调用记录（摘要 + 哈希 + 按店筛选）

- [x] 3.1 只存摘要与哈希，无完整提示词与密钥；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b9_calls.py -q`
- [x] 3.2 记录带店铺，可按店筛选；分页 50/100/200；验证：同上

## 4. 连接器与健康快照

- [x] 4.1 连接器三态分明，鉴权失败单列；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b9_health.py -q`
- [x] 4.2 健康五维定时追加，异常带持续时间；验证：同上

## 5. system.html + models.html

- [x] 5.1 诊断页结构 1:1，事件最近 50 条可过滤导出；验证：`cd web && npx playwright test tests/b9-pages.spec.ts`
- [x] 5.2 模型台九列、筛选、展开详情、导出；无「运行一次」；验证：同上

## 6. 版本配置

- [x] 6.1 七个版本位可改，非法位拒绝，改后立即生效；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b9_versions.py -q`
- [x] 6.2 AC-01~AC-13 逐条验收；`openspec validate b9-platform --strict` 通过
