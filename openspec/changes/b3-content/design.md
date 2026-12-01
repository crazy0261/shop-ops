# Design

## Context

- 见 `proposal.md` 的 Why。
- 现状：① 档案、② 定价已在；`server/` 按域四层组织；`web/` 复用原型壳层；本域七张 `cnt_` 表与三页尚未建立。
- 原型：`collect-ins.html`（586 行）、`collect-tiktok.html`（649 行）、`studio.html`（669 行）。
- 文档冲突：附录 A 的状态名（图组「采集/选样/生成/QA/交接」、视频「脚本/分镜/…/交付」）与 D4 §4 的段名不一致；本变更以 **§4 的流程与段**为准，附录 A 只提供字段与状态值域，冲突记录于此。

## Goals / Non-Goals

**Goals:**

- 七张 `cnt_` 表与附录 A 字段一致；采集、图组、视频关键约束在库层兜底。
- 三重去重、配额、四类计数、底图一生一次、QA、交接、八段返工全部可单测。
- 18 条接口；三个页面 1:1 原型。
- AC-01~AC-17 逐条可复现。

**Non-Goals:**

- 小号密码直连、演示样本、界面可调阈值。
- 本机快照扫描、DesignKit 任务、ins 连小号三个清单外动作（D4 §7.2 注）。
- 跨域发布；交接只生成 ⑤ 的计划草稿。

## Decisions

1. **状态值域**：`cnt_sets.status` 五值 `select / generate / qa / handoff / blocked`；`cnt_productions.stage` 八值 `direction / prompt / qc / generate / return / diagnose / publish / blocked`（§4.2 七步 + 阻断终态）。中文只在界面。
2. **三重去重是纯函数**：`is_duplicate(new, existing)` 同时比较 64 位指纹汉明距离、时长差、作者；作者为空跳过作者条件。阈值 `FP_DISTANCE=8`、`DURATION_DELTA=2`、`QUOTA_KEEP=3` 为模块常量，接口与页面不暴露。
3. **四类计数**：`kept / duplicate / quota_dropped / degraded` 分开返回；缺指纹进 `degraded`，永不进 `duplicate`。
4. **底图一生一次用表达式唯一索引**：`cnt_batches_gen.params` 存 `base_fingerprint`，建部分唯一索引 `(product_id, (params->>'base_fingerprint')) WHERE params ? 'base_fingerprint'`，不新增列。
5. **图批只增不改**：`cnt_batches_gen` 不加更新接口；资产血缘 `parent_asset_id` 只追加。
6. **QA 六项存 JSONB**：六个布尔 + `reviewer`；缺项或复核人为空不能进组。
7. **交接五条件由后端返回**：张数、QA、版权、店铺、图文白名单；页面只渲染原因。交接幂等键为图组 ID，重复返回「已交接」。
8. **视频八段**：每段推进写 `cnt_production_events`；回传校验时长 ±2 秒、短边 ≥540、长边 ≥960、比例 9:16/1:1/16:9、水印三态；两次返工仍不过置 `blocked`，不可清零。
9. **采集通道**：只接受人在场的合规适配器；未连接返回 503/禁用态，不返回样本。任何演示数据不入库。
10. **字段白名单与冲突**：附录 A 未列 `workspace_id`，故样本唯一用 `(channel, external_id)`；`cnt_set_assets` 用 `(set_id, file_id)` 判重；§8.2 中「工作区」「底图指纹」等无法直接落列，用表达式索引或应用层校验补齐，不增字段。

## 数据设计（七张 `cnt_` 表，附录 A 白名单）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `cnt_samples` | id / channel（ins\|tiktok）/ external_id / author / title / fingerprint / duration_sec / metrics / metrics_missing / copyright（四值）/ copyright_note / narrative / collected_at | 唯一（channel, external_id）；版权四值；已授权/自有必须有备注；指纹空须带降级标记 |
| `cnt_batches` | id / channel / targets / per_target / counts / created_at | 目标 ≤5、per_target ≤200（库 CHECK） |
| `cnt_sets` | id / product_id / store_id / status（五值）/ style_thread_id / qa_passed_count / created_at | 状态白名单；qa_passed_count ≥0 |
| `cnt_set_assets` | id / set_id / file_id / role / qa / parent_asset_id / region_ratio / created_at | 唯一（set_id, file_id）；region_ratio 0–45 |
| `cnt_batches_gen` | id / product_id / model / seed / params / status / created_at | 表达式唯一（product_id, base_fingerprint）；状态白名单 |
| `cnt_productions` | id / store_id / product_id / set_id / stage（八值）/ rework_count / blocked_reason / created_at | stage 白名单；rework_count 0–2 |
| `cnt_production_events` | id / production_id / stage / event / detail / created_at | 只追加触发器 |

索引：`cnt_samples(channel, collected_at desc)`、`cnt_samples(fingerprint)`、`cnt_samples(author, (narrative->>'template'))`、`cnt_productions(store_id, stage)`、`cnt_set_assets(set_id)`、`cnt_batches_gen` 表达式唯一。

## 接口（18 条，D4 §7.2）

samples 列表/采集/去重/详情；sets 列表/建组/详情/加图/交接；productions 列表/建单/方向/提示词/质检/生成/回传/轨迹/交接。错误码 400/404/409/422/503。

## 验收矩阵（D4 §12）

| 编号 | 判据 | 落地验证 |
|---|---|---|
| AC-01 | 同参数跑两次样本数不变 | 采集幂等用例 |
| AC-02 | 6 个目标、201/个被拒 | R-01 用例 |
| AC-03 | 自有版权缺备注保存失败 | R-03 用例 |
| AC-04 | 只命中指纹不命中时长不算重复 | 三重去重用例 |
| AC-05 | 缺指纹计降级，不进重复 | R-07 用例 |
| AC-06 | 同作者同模板第 4 条配额剔除，原件仍在 | R-06 用例 |
| AC-07 | 缺封面显示缺封面，无占位 | R-09 用例 |
| AC-08 | 同一底图第二次生成被拒 | 表达式唯一索引 + 用例 |
| AC-09 | 档案更新后线程 stale，必须重绑 | R-11 用例 |
| AC-10 | 无密钥只出占位，QA 不可用 | R-12 用例 |
| AC-11 | 少勾一项或复核人空不能进组 | R-13 用例 |
| AC-12 | 46% 区域被拒；占位图作父图被拒 | R-15 用例 |
| AC-13 | 1 张图不能建组；未确认版权不能建组 | R-14 用例 |
| AC-14 | 二次交接提示已交接，不建第二条 | 幂等用例 |
| AC-15 | 交接后当日配额不变 | 用例 |
| AC-16 | 时长差 3 秒、短边 539、水印未核验被拦 | 回传校验用例 |
| AC-17 | 第二次返工仍不过 → 阻断，不能清零 | 八段用例 |

## Risks / Trade-offs

- [附录 A 缺唯一键所需列] → 用表达式索引与应用层校验补齐，不增列。
- [指纹距离实现依赖哈希格式] → 统一 64 位感知哈希，距离用汉明距离；测试固定样本。
- [线程 stale 无独立时间戳] → 用 `prd_products.updated_at > cnt_sets.created_at` 判定，注明近似口径。
- [视频八段名与附录冲突] → 以 §4.2 为准，附录只取值域数量。

## Migration Plan

1. 迁移 0005 建七张 `cnt_` 表、约束、索引、事件只追加触发器。
2. 旧 ins/TikTok 样本无指纹标「降级」；指标为 0 的历史行转「待补」；底图使用记录缺失标「使用记录缺失」。
