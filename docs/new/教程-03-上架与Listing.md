# 教程 03 · 上架与 Listing（B2，4 步）

> **只看 `▶` 开头的那一行，和它下面的方框。** 方框内容一字不改粘进 Claude Code 回车，其余说明可以不看。
> 前置：教程 01、02 做完（档案七态在、选品结论能出）。本域交付：生成草稿 → 22 项预检 → 放行入队。
> 规则 R-01~R-14、22 项预检、接口 14 条、验收 AC-01~AC-12 全在 `域设计-03-上架与Listing.md`（下称 D3）。

---

## 步骤 1 · 写规格 + 拆票

▶ 输入给 Claude Code

```
跑 psql -d shopops -c "\dt" 确认 prd_products 与 cfg_stores 在，不在就停下告我。
然后用 /opsx:propose b2-listing 建变更单。范围只用 docs/new/域设计-03-上架与Listing.md 的
§4 七态与队列六态、§5 规则 R-01~R-14 与 22 项预检、§7 接口 14 条、§8 五张 lst_ 表、§9 两个页面；
字段以本文附录 A 为准，不许超出。
本域页面 1:1 照 docs/ui-v0.2/listing.html、queue.html：先读文件再动手，版式、区块顺序、列数、文案、交互都不改，不自造组件、不重绘配色。
三条硬口径写进规格：一店一国，市场与语言由店铺国家带出，计划不许自选国家；
22 项预检里第 4 项是提醒不是硬错，第 15 项随属性闸门动态扩展，总数可能超过 22；
任一字段变更版本 +1，旧预检结果必须标失效，拿旧结果放行算缺陷。
不做多国混发、不做跨店批量生成、不做无限重试。
验收标准直接用 D3 §12 的 AC-01~AC-12，一条一条写。
校验通过后，用 /to-tickets 拆成 6 张票，落 .scratch/b2b/issues/，01 起编号，
每票给：一句话目标、一条验收命令、blocked by、对应 D3 章节号。
最后把 validate 结果和票名列表一起贴给我。
```

通过：`Change 'b2-listing' is valid` + 6 个票文件名。

---

## 步骤 2 · 逐票实现（6 次）

每票两下：先 `/clear` 回车，再发下面这行。

▶ 输入给 Claude Code（把票号名字换成表里的）

```text
/implement .scratch/b2b/issues/<票号>-<名字>.md   做完按票里的验收命令自己验一遍，把结果贴给我
```

| 票 | 一句话 | 通过（你看到什么） |
|---|---|---|
| 01 | 五张 `lst_` 表 + 约束 + 索引 | 店铺列非空约束生效；列表按店过滤的测试全绿 |
| 02 | 规则内核 R-01~R-14 + 22 项逐项单测 | 22 项每项都有「过」和「不过」两个用例 |
| 03 | 生成与双闸门、版本失效 | 被拦的草稿能落库；改一个字段后旧预检显示失效 |
| 04 | 队列执行器（串行 + 节奏 + 重试上限） | 同一条目不会被两个消费者拿到；重试到上限置失败，不无限跑 |
| 05 | 上架台 `listing.html` + 队列 `queue.html` | 七步条、六态聚合、被拦原因逐条列出 |
| 06 | 端到端 AC | AC-01~AC-12 逐条有证据 |

---

## 步骤 3 · 验收 + 归档 + 提交

▶ 输入给 Claude Code

```
按 docs/new/域设计-03-上架与Listing.md §12 的 AC-01~AC-12 逐条验收，每条给「通过 / 不通过 + 证据」，
不通过的先修再跑。全绿之后：
openspec validate b2-listing && openspec archive b2-listing --yes
然后 git add server web openspec 并提交，信息用「B2: 上架与Listing，五表、14 条规则、22 项预检、14 接口」。
```

通过：12 条全绿 + `archived as` + 一个提交号。

---

## 步骤 4 · 你亲手点一遍

▶ 输入给 Claude Code

```
跑 make dev，把访问地址给我。
```

打开上架台点四件事：① 不选店铺时「生成」按钮是灰的且带原因 ② 找一条缺市场价的商品，看它被第 16 项拦住并说清缺什么 ③ 改一个字段后，旧的预检结果显示「已失效」 ④ 打开发布队列页，看条目按顺序排、节奏是 20 秒。

---

## 出错时

| 现象 | 发这句 |
|---|---|
| 页面和原型长得不一样 | `停。先打开 docs/ui-v0.2/listing.html 逐块读，按它的区块顺序、列数、文案重做，不许自造版式和配色。` |
| 存状态值时报 `invalid input value for enum ...: "已发布"` | `状态列存英文枚举值，中文只在前端展示。按附录 A 的值域改，不要往库里写中文。` |
| 建外键时报 `there is no unique constraint matching given keys for referenced table` | `外键只能指向主键或唯一列。给被引用的列加唯一约束，或改成引用主键。` |
| 同一店铺同一时段出现两条「进行中」的队列条目（不报错） | `用部分唯一索引兜住：create unique index ... on lst_queue_items (store_id) where status = 'running'。` |
| 22 项预检写成「只有 22 个布尔」 | `预检结果是可扩展的条目列表，每项带编号、是否硬错、失败说明。第 15 项会随属性闸门变多，不能写死 22。` |
| 改了字段，旧预检还算数 | `版本 +1 时把旧预检标失效。放行前必须校验预检版本等于当前版本，不等就拒绝。` |
| 队列重试停不下来 | `重试要有上限，到上限置失败等人处理。发布类任务一律不自动重试。` |
| 页面上出现「多国混发」或国家下拉 | `一店一国。国家由店铺带出，页面不许出现国家选择器。` |

---

## 附录 A · 五张表必须有的字段（AI 不许超出）

- **`lst_listings`**：id / store_id（非空）/ product_id / title / status（七态）/ version / category_leaf / price / currency / language / source_snapshot
- **`lst_listing_versions`**：id / listing_id / version / payload / changed_by_kind / created_at（只追加）
- **`lst_prechecks`**：id / target_type（listing｜publish）/ target_id / version / items（条目数组：编号 / 名称 / 硬错与否 / 是否通过 / 说明）/ passed / created_at
- **`lst_category_maps`**：id / internal_path / platform_leaf / verified / verified_at
- **`lst_queue_items`**：id / store_id / listing_id / seq / status（六态）/ interval_sec（10/20/30/60）/ attempts / last_error / lease_until

Listing 七态：草稿 → 预检中 → 可提交 → 已入队 → 发布中 → 已发布 / 已驳回（一步不跳）。
队列六态：待入队、排队中、执行中、成功、失败、已取消。节奏默认 20 秒。
「产品发布队列」归本域（D3 口径），⑤ 只管发布计划，不要两边各建一套队列。
