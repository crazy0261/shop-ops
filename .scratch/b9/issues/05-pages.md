# 05 — 系统诊断 system.html + 模型台 models.html

**一句话目标：** 两页 1:1 原型；诊断无编辑入口，模型台无「运行一次」。

**Blocked by:** 03 调用记录、04 连接器与健康

**对应 D9：** §9.1 页面清单、§9.2–§9.4 结构、§12 AC-08~AC-10

**验收命令：** `cd web && npx playwright test tests/b9-pages.spec.ts`

**Status:** done

- [x] 诊断页 Worker/模型通道、事件日志、三张跳转卡；事件最近 50 条可过滤导出
- [x] 模型台九列、筛选、展开详情；无运行入口；不显示完整提示词
- [x] 连接器鉴权失败单列；色值只取 `:root`
