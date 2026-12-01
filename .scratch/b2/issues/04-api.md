# 04 — 接口 8 条

**一句话目标：** D2 §7.2 的 8 条接口可调通，「没算」与「算出来是 0 分」在响应里能分开。

**Blocked by:** 01 四张表、02 规则内核、03 跑批与指纹

**对应 D2：** §7.1 统一约定、§7.2 接口清单 8 条

**验收命令：** `cd server && ../.venv/bin/python -m pytest tests/test_b2_api.py -q`

**Status:** done

- [x] 成本卡 GET/PUT：六项 + 汇总、按店覆盖、保存即重算
- [x] 市场输入 GET/PUT：未录入返回 null + 原因，逐项来源
- [x] runs / decisions / rates：分页筛选、六项明细、汇率不可用 503；无批量导入成本与批量费率接口
