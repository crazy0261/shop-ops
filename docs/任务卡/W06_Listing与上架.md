# W06 · Listing 与上架（生成 → 双闸门 → 预检 → ready → 沙箱 live）

> 一页纸任务卡 ｜ 组：G2 ｜ 预计 150 分钟 ｜ 页面：`/pages/上架台.html?ws=g2demo`
> 代码位置：`app/modules/m3_listing/`

## 目标

把商品变成一条**能过审的英文 Listing**，并且走完状态机：`draft → precheck → ready → submitted → live`。每一步都有闸门，不许"一键跳过"。

## 输入

- W05 的 20 条 `g2demo` 商品（含成本/市场价/图片）
- 市场口径（US）：标题 25–255 字符；卖点 3–5 条、每条 ≤220 字符；描述 200–4000 字符；主图 ≥800px、1–9 张

## 步骤

1. **停服务**，重置 Listing：`PYTHONPATH=app .venv/bin/python -m modules.m2_product.selection.demo_seed --reset --reset-listings`
2. 起服务，打开 `/pages/上架台.html?ws=g2demo`
3. 点 **批量生成草稿**：20 条 `draft`，首屏就能看到"下一步该点哪"
4. 看一条详情：标题、五点、描述、类目路径；语言必须是英文，不许中文直搬
5. 点 **批量预检**：每条给出 hard/warn 清单；硬错必须为 0 才能往下
6. 处理警告：图片 <800px 的换图；标题过短的补到 25 字符以上；描述 <200 字符的补场景与规格
7. 点 **ready** → **传图**（≥1 张、≤9 张，主图 800px 以上）→ **一键上架**（沙箱）
8. 打开事件链：`listing.drafted → listing.precheck_passed → listing.ready → listing.images_uploaded → listing.submitted → listing.live`，一条不少

## 验收

```bash
.venv/bin/python -m pytest tests/test_w6.py -q
curl -s "http://127.0.0.1:8790/api/v1/m3/listing_overview?workspace_id=g2demo"
```

- [ ] 20 条 Listing 硬错 0，最终 `live=20`（沙箱，非真实发布）
- [ ] 六类事件按顺序齐全，`precheck_json` 落库可查
- [ ] 中文标题被 `E_LISTING_LANG_SCRIPT` 拦住（这是正确行为，不是 Bug）
- [ ] 图片规格不合格会被 `PRE_IMAGE_SPEC` 拦住；少于 1 张或多于 9 张也不行
- [ ] 未过审的 Listing 只能 `SELF_ONLY`，不能直接公开发布

## 常见坑

| 症状 | 原因 | 怎么办 |
|---|---|---|
| G1 的 100 条一生成就被拦 | 标题是中文、mock 无翻译 | 用 `g2demo` 的英文夹具；真实场景先配好翻译/人工英文化 |
| 预检一堆 `PRE_PRICE` | 没市场价 | 先回选品台补市场价，再生成 Listing |
| 点"上架"没反应 | 状态不是 `ready` 或没传图 | 按状态机顺序走：ready → 传图 → 提交 |
| 提示 `platform_check` 不过 | 没有测试店凭据 | 沙箱模式下这是预期；不要伪造凭据绕过 |
| 同一条重复提交 | 连点/重试策略 | 用 `listing_sync` 对账，别重复造单 |

## 做完交什么

代码 + `tests/test_w6.py` + `docs/W6_Listing与上架.md` + `docs/evidence/`（上架台列表与详情截图 + 事件链日志）+ `CHANGELOG.md` 一行。
