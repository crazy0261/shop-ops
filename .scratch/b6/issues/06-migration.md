# 06 — 迁移与收口

**一句话目标：** 旧配置导入，未归属店铺标「待复核」；导出只出掩码；AC-01~AC-15 全绿。

**Blocked by:** 01–05

**对应 D8：** §8.4 迁移来源、§5 R-05/R-14、§12 AC-05/AC-15

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b6_migration.py -q`

**Status:** done

- [x] 旧本机 1688 配置导入插件表并加密；无归属凭据归迁移默认店并标「待复核」
- [x] 导出店铺/插件只含掩码；读凭据产生审计（无值）
- [x] `openspec validate b6-config --strict` 通过
