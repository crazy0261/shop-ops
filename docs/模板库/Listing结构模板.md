# Listing 结构模板（US · 英文）

> 适用市场：US ｜ 语言：英文 ｜ 硬约束来自本地预检：标题 25–255 字符；卖点 3–5 条、每条 ≤220 字符；描述 200–4000 字符；图片 1–9 张、主图 ≥800px

## 适用条件

- 商品档案必填字段齐全（标题英文化、成本、尺寸、材质、主图）
- 目标市场语言是英文；中文标题直接搬会被 `E_LISTING_LANG_SCRIPT` 拦住
- 没有品牌授权时，标题里不许出现他人品牌名

## 通用骨架

### 标题（25–255 字符）

```
[核心名词] [关键规格] [数量/包装] [使用场景/人群] - [差异化短句]
```

- 核心名词必须是买家搜索词（storage box / car organizer / kitchen rack）
- 规格写真实数值与单位（45L、17.7 x 11.8 x 9.8 in）
- 差异化只写可核实的事实（collapsible、stackable、non-slip base）
- 不堆关键词、不写 "best / #1 / 100% / premium quality" 这类空话

### 五点卖点（3–5 条，每条 ≤220 字符）

| # | 写什么 | 例子骨架 |
|---|---|---|
| 1 | 是什么 + 核心规格 | `45L collapsible storage box, 17.7 x 11.8 x 9.8 in, holds 2 queen quilts.` |
| 2 | 材质 + 做工 | `Rigid PP shell with reinforced corners; wipe-clean surface, no fabric lining.` |
| 3 | 场景 | `Fits closet shelves, under-bed gaps and car trunks; stacks two-high.` |
| 4 | 使用细节 | `Tool-free assembly: fold flat in 3 seconds, lid doubles as a tray.` |
| 5 | 包装清单 | `Package includes: 1 storage box, 1 lid, 1 divider.` |

### 描述（200–4000 字符，三段）

1. **一段话讲清楚**：这是什么、解决什么问题（3–4 句，不夸张）
2. **规格表**：尺寸/重量/材质/容量/承重（只写档案里有的）
3. **使用与保养 + 包装清单 + 声明**：怎么用、怎么清洁、包含什么、哪些是"需自备"

## 分品类要点

### 家居收纳

- **适用条件**：尺寸、容量、材质确定；堆叠/折叠方式能演示
- **强调**：容量（升）、堆叠高度、能否折叠、内径 vs 外径
- **反例**：写 `unlimited storage` / `fits everything`；把内径当外径；容量与尺寸自相矛盾

### 汽车用品

- **适用条件**：适配范围核实过（车型/座位/尺寸），或真的通用
- **强调**：适配、固定方式（绑带/卡扣/防滑底）、清洁方式、包装数量
- **反例**：`universal fit for all cars`；主图出现车标；写 `removes all odors permanently`

### 日用百货（厨房/宠物/户外）

- **适用条件**：材质与安全承诺有依据；宠物用品不涉医疗；户外承重有标注
- **强调**：容量、适用体重/尺寸、承重、折叠后尺寸
- **反例**：`food-grade` 无报告；`cures joint pain`；`holds 200kg` 无依据；`lifetime warranty` 未提供

## 合规红线（闸门必查）

| 类别 | 不许出现 |
|---|---|
| 绝对化 | best / #1 / top-rated / 100% / never / always / guaranteed |
| 医疗功效 | cure / treat / heal / anti-inflammatory / medical-grade（无资质） |
| 虚假证明 | 编造评价数、销量、认证编号、"Amazon's Choice" |
| 品牌侵权 | 他人商标、名人姓名、影视 IP |
| 前后对比 | before/after、使用前后效果对比（图与文案都算） |
| 未核实承诺 | 防水等级、抗菌、食品级、终身保修（无依据一律删） |

## 自检清单

- [ ] 标题 25–255 字符，全英文，无绝对化词
- [ ] 卖点 3–5 条，每条 ≤220 字符，每条只讲一个可核实事实
- [ ] 描述 200–4000 字符，含规格表与包装清单
- [ ] 每个数字都能在 `product_fields` / `products` 里找到
- [ ] 图片 1–9 张，主图 ≥800px，无文字贴片/水印/人物
- [ ] 类目路径与 `category_id` 对得上
- [ ] 价格与市场价有来源，不是拍脑袋
