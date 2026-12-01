# 05 — 上架台 listing.html + 队列 queue.html

**一句话目标：** 两页 1:1 照原型：七步条、5 KPI、7 列表格、操作台面板、队列六态与重试入口。

**Blocked by:** 03 生成与版本失效、04 队列执行器

**对应 D3：** §9.1 页面清单、§9.2 页面结构、§9.3 五层归属、§9.4 前端禁止事项、§9.5 关键交互口径

**验收命令：** `cd web && npx playwright test tests/b2b-pages.spec.ts`

**Status:** ready-for-agent

- [ ] 上架台七步条、KPI 5 张、Listing 表 7 列、操作台面板与原型一致
- [ ] 队列页节奏、六态 KPI、队列表、失败重试入口与原型一致；色值只取 `:root`
- [ ] 无市场下拉；Readiness 数字来自后端；提醒可见；被拦与失败分开；版本失效可见
