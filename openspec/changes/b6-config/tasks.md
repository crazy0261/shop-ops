# Tasks

## 1. 四张表（含 cfg_stores 补字段）+ 加密端口

- [x] 1.1 迁移补 `cfg_stores` 约束/索引，不 drop 不重建；建 `cfg_accounts` / `cfg_plugins` / `cfg_credentials`；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6_schema.py -q`
- [x] 1.2 别名唯一、国家非空、状态二值、测试标记不可清空；账号/插件/凭据约束；验证：同上
- [x] 1.3 加密端口：密文入库、后端生成掩码、无明文列；验证：同上

## 2. 店铺读取接口 + 店铺上下文

- [x] 2.1 12 条接口 + 删除接口；无店铺依赖接口 400；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6_api.py -q`
- [x] 2.2 切店规则：本机记忆、停用店不出现在选择器、越界详情退回；验证：同上
- [x] 2.3 删除判定四类业务数据 + 测试店 409，不级联；验证：同上

## 3. 店铺配置 stores.html

- [x] 3.1 提示条、工具栏、7 列列表、新增编辑抽屉、删除确认 1:1；验证：`cd web && npx playwright test tests/b6-pages.spec.ts`
- [x] 3.2 别名重复标红；有数据的店删除置灰并给原因；测试店无删除按钮；验证：同上

## 4. 发布账号 store-accounts.html

- [x] 4.1 6 列列表、授权三态、新增表单、刷新授权；验证：`playwright tests/b6-pages.spec.ts`
- [x] 4.2 同店同号重复被拒；配额缺失显示「待补」；验证：同上

## 5. 插件配置 plugins.html

- [x] 5.1 三条固定、字段抽屉、测试连接；验证：`playwright tests/b6-pages.spec.ts`
- [x] 5.2 三条配满「新增」置灰；白名单外字段被拒；验证：同上

## 6. 迁移与收口

- [x] 6.1 旧配置导入；未归属店铺标「待复核」；导出只出掩码；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6_migration.py -q`
- [x] 6.2 AC-01~AC-15 逐条验收；`openspec validate b6-config --strict` 通过
