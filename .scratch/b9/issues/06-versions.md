# 06 — 版本配置（七位可改，不发版）

**一句话目标：** 七个版本位可改、非法位拒绝、改后立即生效，不需要重启。

**Blocked by:** 01 四张表 + 能力注册表

**对应 D9：** §5 R-08、§7.2 `/versions`、§8.2 版本位七值

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b9_versions.py -q`

**Status:** done

- [x] 七个位可改并立即生效
- [x] 非法位名返回 409/400，不改数据
- [x] 不需要发版或迁移
