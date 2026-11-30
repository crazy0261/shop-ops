# Design

## Context

- 见 `proposal.md` 的 Why。
- 现状：`server/` 已按「域一包、四层」组织；① 的 `prd_products` 已存在且只读引用本域；`web/` 已复用原型 `shell.css` / `shell.js`；本域四张 `prc_` 表尚未建立。
- 约束：金额口径覆盖 `AGENTS.md` 第 6 条，本域一律 `numeric(12,2)`；判定只存英文三词；字段白名单为教程 02 附录 A。
- 原型：`app/ui-v0.2/pricing.html`（590 行）是唯一页面蓝本。

## Goals / Non-Goals

**Goals:**

- 四张 `prc_` 表与附录 A 逐列一致，默认卡唯一、判定三值、批次只读。
- R-01~R-11 纯函数化，判定顺序固定：硬门槛 → 总分 → 封顶。
- 8 条接口，缺值与不出分可区分。
- 页面 1:1 原型；判定中文只在界面。
- AC-01~AC-12 逐条可复现。

**Non-Goals:**

- 批量导入成本、按类目批量设置费率（D2 §7.2 明确不加）。
- 判定回写 ① 档案状态（D2 §4.3 明确不回写）。
- 汇率生产（⑥ 持有，本域只透传）。

## Decisions

1. **金额列 `numeric(12,2)`**。六项成本、落地成本、保本价、结论分数全部定点；接口返回定点字符串。备选：整数分——与本域 D2 口径冲突且覆盖 AGENTS 第 6 条，弃用。
2. **默认成本卡唯一用 `UNIQUE (product_id, store_id) NULLS NOT DISTINCT`**。PG 的普通唯一索引把 NULL 视为互不相等，会让默认卡出现两行；用 `nulls not distinct` 从库层兜底（教程 02 明确）。
3. **落地成本与保本价是派生列**。`landed_cost` 用库层生成列（采购 + 头程 + 尾程）强制派生；`breakeven` 在应用层算完写入（需要读费率，生成列读不了别的表）。“不提供手写入口”由生成列与写接口双重保证。
4. **判定三词英文枚举**。库层 CHECK + 领域枚举双保险；`worth/watch/pass` 到中文的映射只在前端工具层。
5. **判定顺序固定**：R-01 缺采购价 → 不出分；R-05 计费重不可得 → 不出分；R-04 六项任一项待补 → 不出分；R-08 硬门槛 → pass；R-08 总分区间；R-02 缺市场价封顶 watch；R-09 缺失/估算/演示封顶 watch。
6. **指纹是规范 JSON 的哈希**：成本、重量、尺寸、类目、市场、权重、费率按固定键序序列化后取 SHA-256；同输入同指纹。幂等键 `(workspace_id, fingerprint)` 唯一，重复 POST 返回同一批次。
7. **跑批单事务**：批次头与全部结论同生共死；单商品异常写一条 `pass` + 不出分原因（`total_score=null`）继续。
8. **市场输入独立表**。竞争三项与内容三项无独立录入页面（D2 §13.3 Q-03），通过市场输入 PUT 接收；未提供即按缺数据处理，触发维度缺数据与封顶，不按 0 分。
9. **供应商独立分**。五项权重 30/25/15/15/15，缺任一项 → 供应商分待补；不入总分（D2 §13.3 Q-04 按此口径记录）。
10. **页面复用壳层**。`pricing.html` 只引 `assets/shell.css`、`assets/shell.js`；页面脚本负责取数与渲染，不计算判定；演示免责声明取后端 `has_demo` 标记。
11. **汇率透传**。`GET /pricing/rates` 读取 ⑥ 的发生日汇率；不可用返回 503，不内置默认值。
12. **批次头一次性写全**。`prc_runs` 与 `prc_decisions` 都有只读触发器，跑批必须在内存算完全部结论后，用最终 `product_count / missing_count / has_demo` 插入批次头，再写结论，MUST NOT 先插头再回改计数。
13. **档案不做物理删除**。`prc_decisions.product_id` 为 RESTRICT：一旦参与过排名，档案只能改状态（归档/驳回），不能物理删除，保证历史批次可解释。

## 数据设计（四张 `prc_` 表，附录 A 白名单）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `prc_cost_cards` | id / product_id / store_id（可空）/ purchase / first_leg / last_leg / commission / ads / return_loss / billable_weight / landed_cost / breakeven / weight_basis / updated_at | 唯一（product_id, store_id）NULLS NOT DISTINCT；金额 `numeric(12,2)`；派生列不可手写 |
| `prc_market_inputs` | id / product_id / market_price / category_fee_rate / same_sku_supply / price_band / review_barrier / visual_score / scene_count / pain_keywords / source / updated_at | 唯一（product_id） |
| `prc_runs` | id / workspace_id / fingerprint / weights / product_count / missing_count / has_demo / created_at | 唯一（workspace_id, fingerprint）；权重与指纹不可更新 |
| `prc_decisions` | id / run_id / product_id / margin_score / compete_score / content_score / total_score / verdict / hard_gate_hit / capped_reason / detail | verdict ∈ {worth,watch,pass}；唯一（run_id, product_id） |

索引：`prc_decisions(run_id, total_score DESC NULLS LAST)`、`prc_decisions(run_id, verdict)`、`prc_decisions(product_id, run_id)`、`prc_cost_cards(product_id, store_id)` 唯一、`prc_cost_cards(store_id)`。结论与批次均加只读触发器；`run_id` 是随机 UUID，“最近一批”按 `prc_runs.created_at` 排序。

## 接口（8 条，D2 §7.2）

`GET/PUT /pricing/costs/{product_id}`、`GET/PUT /pricing/market-inputs/{product_id}`、`POST /pricing/runs`、`GET /pricing/runs/{id}`、`GET /pricing/decisions/{product_id}`、`GET /pricing/rates`。错误码 400/404/409/422/503。

## 验收矩阵（D2 §12）

| 编号 | 判据 | 落地验证 |
|---|---|---|
| AC-01 | 缺采购价：无分数、有原因、不出现 0 分 | R-01 单测 + 排名接口断言 |
| AC-02 | 缺市场价：最高观察 | R-02 单测 + 批次断言 |
| AC-03 | 毛利率 24% 直接不做 | R-08 单测 + 批次断言 |
| AC-04 | 全库无第四种结论值 | CHECK 约束 + 全表扫描断言 |
| AC-05 | 同批次复读六项加总与保本价可逐项复现 | 结论 detail 与页面复算断言 |
| AC-06 | 同输入同指纹；改任一输入指纹变 | 指纹单测 + 两次跑批断言 |
| AC-07 | 旧批次不可改；重跑产生新批次 | 只读约束 + 重跑断言 |
| AC-08 | 演示批次无值得做，降级原因可见 | R-09 单测 + 批次断言 |
| AC-09 | 供应商分变化不影响总分 | R-10 单测 + 跑批断言 |
| AC-10 | 切店后成本卡按覆盖变化，排名不消失 | 成本卡接口 + 批次断言 |
| AC-11 | 连续保存 10 次金额末位不变 | numeric(12,2) 存取断言 |
| AC-12 | CSV 与页面列一致，含批次与指纹 | 导出接口 + 页面断言 |

## Risks / Trade-offs

- [计费重单位不统一] → 页面展示实重 / 体积重 / 计费重三值，录入统一单位。
- [演示与真实数据混排] → 批次级 `has_demo`，页面强制免责声明；演示数据不得判 worth。
- [竞争/内容输入无录入界面] → 通过市场输入 PUT 接收；缺失按缺数据处理，不让总分虚高。
- [费率或汇率缺失导致大面积不出分] → 明确返回 503/422 与缺项，不用默认值兜底。

## Migration Plan

1. 迁移 0003 建四张 `prc_` 表、约束、索引、`nulls not distinct` 默认卡索引。
2. 旧选品卡/成本表能对上的直接搬；拆不出的标「待补」，不反推拆项。
3. 无指纹的历史批次补生成指纹并标「历史导入」。
