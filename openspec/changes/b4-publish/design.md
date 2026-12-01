# Design

## Context

- 见 `proposal.md` 的 Why。
- 现状：③ 的 `lst_prechecks` 已存在（`target_type` 支持 listing / publish）；`cfg_stores` 在；本域六张 `pub_` 表与发布工作台尚未建立。
- 原型：`publish.html`（474 行）。
- 文档冲突：附录 A 末尾的状态名（预检中/待确认/排队中/已取消；未知/审核中/在线/被拒/已下架）与 D5 §4 不一致。本变更以 **§4** 为准：本地 10 态 = 草稿/已预检/待发/已授权/发布中/已发布/待核对/漏发/失败/已归档；远端 5 态 = 未提交/处理中/成功/失败/待核对。附录 A 只提供字段与值域数量。

## Goals / Non-Goals

**Goals:**

- 六张 `pub_` 表按附录 A 字段；本地态与远端态分表。
- R-01~R-16，授权作废单点。
- 12 项预检复用 `lst_prechecks`，固定不扩展。
- 30 秒扫描幂等；漏发只记不补。
- 发布工作台 1:1 原型。
- AC-01~AC-18 可复现。

**Non-Goals:**

- 多平台混发、跨店批量生成、无限重试。
- 平台侧隐私级别、视频 AI 标识、付费合作参数（能力缺项，显式提示）。
- 真实平台回执的保证；沙箱与交接单是一等公民。

## Decisions

1. **双状态分表**：`pub_plans.local_status` 十值；`pub_remote_status.remote_status` 五值且一计划一行。列表双列返回；远端不覆盖本地（仅远端失败可驱动已发布→失败）。
2. **状态码**：local = draft/prechecked/ready/authorized/publishing/published/to_verify/missed/failed/archived；remote = not_submitted/processing/success/failed/to_verify。中文只在界面。
3. **授权作废单点**：一个纯函数 `revocation_required(before, after)` 比较内容、时间、店铺账号、预检计划值四类；任何写路径只调用它，页面与扫描器不得自行判断。
4. **预检复用**：本地 12 项结果写 `lst_prechecks(target_type='publish', target_id=plan_id, version)`；不新建表。12 项固定，第 2/4/6 项为待确认。
5. **平台预检**：仅视频；原文原因原样存 `pub_events`/预检项；带 `expires_at`（存于 items 或事件 detail），过期不得沿用。图文详情固定显示「无平台预检」。
6. **扫描器**：每 30 秒查 `local_status='authorized' AND scheduled_at <= now()`；以（计划, 版本）幂等领取；启动时发现跨过排期 → missed，并写事件。missed 不占配额、不改时间、不自动重排。
7. **失败不重试**：发布任务失败只记 failed 与原因，人工重发（新建草稿或重排）；无自动重试。
8. **三轨**：channel = real / sandbox / browser；计划创建时定轨，不可被更新自动改；沙箱回执 `SBX-*` + `simulated=true`；交接单回填必须帖子地址。
9. **配额**：平台返回值原样记录；缺省为 null 显示「待补」；两层校验（店铺/账号）；不内置 15/8。
10. **字段冲突**：附录 A 无 `workspace_id/platform`，计划号唯一用 `plan_no`；`channel` 按 §5.4/§8.2 用三值（附录只列真实/沙箱）。

## 数据设计（六张 `pub_` 表，附录 A 白名单）

| 表 | 字段 | 关键约束 |
|---|---|---|
| `pub_plans` | id / store_id（非空）/ account_id（非空）/ plan_no / content_type（video\|image）/ source_kind（production\|set\|manual）/ source_id / local_status（10 态）/ version / channel（real\|sandbox\|browser）/ scheduled_at / timezone / country / language | 店铺/账号非空；plan_no 唯一；状态/类型/渠道白名单；version >0 |
| `pub_authorizations` | id / plan_id / version / authorized_by / authorized_at / acknowledged | 唯一（plan_id, version）；acknowledged 必须为真 |
| `pub_receipts` | id / plan_id / platform_post_id / raw_text / simulated / created_at | 唯一（plan_id） |
| `pub_remote_status` | id / plan_id / remote_status（5 态）/ raw / fetched_at | 唯一（plan_id）；五值白名单 |
| `pub_handoffs` | id / plan_id / instruction / filled_post_url / filled_at | 唯一（plan_id）；完成时 filled_post_url 非空 |
| `pub_events` | id / plan_id / event / from_status / to_status / detail / created_at | 只追加触发器 |

索引：`pub_plans(store_id, local_status, scheduled_at)`、`pub_plans(store_id, scheduled_at)`、`pub_plans(store_id, account_id, scheduled_at DESC)`、授权/回执/远端/交接各 plan_id 唯一、事件 `(plan_id, created_at)`。

## 接口（15 条，D5 §7.2）

计划列表/详情/建/改/本地预检/平台预检/授权/作废/立即发布/重排/查远端/回填/回执/轨道/导出。错误码 400/404/409/422/503。

## 验收矩阵（D5 §12）

| 编号 | 判据 | 落地验证 |
|---|---|---|
| AC-01 | 未选店铺建计划失败 | 接口 400 用例 |
| AC-02 | 12 项逐项可失败，均有修法 | 每项正反例 |
| AC-03 | 2/4/6 待确认不阻断 | 预检用例 |
| AC-04 | 视频未过平台预检不能确认 | 授权用例 + 页面断言 |
| AC-05 | 图文显示无平台预检 | 详情断言 |
| AC-06 | 未勾选确认置灰 | 页面断言 |
| AC-07 | 授权显示版本 vN | 授权用例 |
| AC-08 | 四类变动各触发回退待发 | 单点函数用例 |
| AC-09 | 只查看/刷新不作废 | 用例 |
| AC-10 | 同计划同版本只扫描一次 | 扫描器用例 |
| AC-11 | 跨排期启动变漏发且时间不改 | 扫描器用例 |
| AC-12 | 漏发不占配额 | 用例 |
| AC-13 | 已发布 PATCH 409 | 用例 |
| AC-14 | 图文待核对，人工确认后才已发布 | 用例 |
| AC-15 | 真实失败不改沙箱 | 用例 |
| AC-16 | `SBX-*` + simulated | 用例 |
| AC-17 | 交接单必须回填地址 | 用例 |
| AC-18 | 配额缺返回显示待补 | 用例 |

## Risks / Trade-offs

- [附录 A 缺唯一键列] → plan_no 唯一；workspace/platform 由应用层约束，不增列。
- [远端状态与本地状态漂移] → 只允许远端失败驱动一条转移；其余只读展示。
- [授权作废散落] → 单函数 + 测试四类变更，页面不得判断。
- [沙箱被误当真实] → `simulated=true` 与 `SBX-*` 双标记，详情常驻提示能力缺项。

## Migration Plan

1. 迁移 0006 建六张 `pub_` 表、约束、索引、事件只追加触发器。
2. 旧计划无店铺归默认店并标「迁移补店」；`simulated=true` 回执保留标记；本地配额数字不迁移。
