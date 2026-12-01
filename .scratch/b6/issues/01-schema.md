# 01 — 四张表（含 cfg_stores 补字段）+ 加密端口

**一句话目标：** 补强 `cfg_stores` 不重建，新建三张 `cfg_` 表；库里存密文，接口返回掩码。

**Blocked by:** None — can start immediately

**对应 D8：** §8.1 表清单、§8.2 关键约束、§8.3 索引；字段白名单见教程 08 附录 A

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b6_schema.py -q`

**Status:** done

- [x] 别名 ≤12 唯一、国家非空、状态二值、测试标记不可清空；旧数据保留
- [x] 账号（店, 平台号）唯一、插件 kind 三值唯一、凭据（持有者, 标识, 字段）唯一
- [x] 凭据表无明文列，掩码由后端生成
