# 03 — 12 项预检 + 平台预检

**一句话目标：** 本地 12 项逐项可跑（2/4/6 待确认），结果复用 `lst_prechecks`；平台预检原文不改写且有有效期。

**Blocked by:** 01 六张表、02 规则内核

**对应 D5：** §5.1 本地 12 项预检、§5 R-05/R-06/R-07

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b4_precheck.py -q`

**Status:** done

- [x] 12 项每项可单独触发失败并给修法；2/4/6 不过仍可进待发
- [x] 结果写 `lst_prechecks(target_type='publish')` 并绑版本，不新建表
- [x] 平台预检有有效期，过期不能沿用；图文固定「无平台预检」
