# 03 — 调用记录（摘要 + 哈希 + 按店筛选）

**一句话目标：** 记录只存摘要与哈希，按店可筛，库里找不到完整提示词与密钥。

**Blocked by:** 02 模型网关

**对应 D9：** §5 R-06/R-07、§7.2 `/models/calls`

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b9_calls.py -q`

**Status:** done

- [x] 记录只有 request_digest / response_digest 与摘要
- [x] 记录带店铺，可按店筛选；分页 50/100/200
- [x] 详情不显示完整提示词与密钥
