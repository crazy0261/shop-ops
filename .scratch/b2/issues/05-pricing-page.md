# 05 — 选品定价页 pricing.html

**一句话目标：** `pricing.html` 1:1 照原型，KPI、批次条、排名表九列、选品卡抽屉齐全，判定中文只在界面。

**Blocked by:** 04 接口 8 条

**对应 D2：** §9.1 页面清单、§9.2 页面结构与组件、§9.3 五层归属、§9.4 前端禁止事项、§9.5 关键交互口径

**验收命令：** `cd web && npx playwright test tests/b2-pricing.spec.ts`

**Status:** done

- [x] 区块顺序、KPI 5 张、批次条、排名表九列与原型一致；色值只取 `:root`
- [x] 结论筛选 / 搜索 / 总分下限 / 只看缺数据 / 重置可用；选品卡四区块 + 免责声明
- [x] worth/watch/pass → 值得做/观察/不做；页面不自算分数，不出分不画成 0 分
