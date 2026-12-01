# Spec Delta

## Purpose

提供模型调用与平台通道的横切能力：32 类能力注册、主备切换、MOCK、调用记录、连接器状态、健康快照与版本位，同时保证模型不参与业务判定。

## ADDED Requirements

### Requirement: 模型只写不判

模型输出 MUST 只作为文案、图片或脚本；MUST NOT 作为能否发布、是否调价等业务判定依据。选品评分与经营诊断的判定 MUST 由对应域的规则给出，模型只负责把结论写成话。

#### Scenario: 业务域引用模型结论判定

- **WHEN** 发布或定价逻辑引用模型输出做放行判断
- **THEN** 判为架构违规

### Requirement: 主备切换条件与原因

仅当主用报错、限流或超时三种情况 MUST 切备用；业务性失败 MUST NOT 切备用。切换 MUST 记录原因；主备都失败 MUST 保留两段原始原因。主用未配置 MUST 直接失败。

#### Scenario: 报错切备用

- **WHEN** 主用返回报错
- **THEN** 切备用并记录「是否切备用=是」与原因

#### Scenario: 业务失败不切

- **WHEN** 主用返回业务性失败（非报错/限流/超时）
- **THEN** 不切备用，结果记失败

### Requirement: 无密钥 MOCK

无密钥时调用 MUST 返回结构一致的响应，`model` MUST 标 `mock`，费用 MUST 为 0，MUST NOT 产生真实请求；MUST NOT 返回看起来真实且未标 mock 的数据。

#### Scenario: 无密钥

- **WHEN** 未配置密钥发起调用
- **THEN** 返回 mock 标记与 0 费用，不产生外部请求

### Requirement: 连续失败转人工

同一能力连续失败 3 次 MUST 标记「已转人工」并告警；MUST NOT 无限静默重试。

#### Scenario: 三次失败

- **WHEN** 同能力连续失败 3 次
- **THEN** 记录标「已转人工」

### Requirement: 能力注册与 32 类清单

任务类型 MUST 只能取注册清单（32 类）；未注册类型 MUST 拒绝并说明；MUST NOT 在页面自造类型。

#### Scenario: 未注册类型被拒

- **WHEN** 提交未注册能力
- **THEN** 返回 400

### Requirement: 记录隐私与按店归因

调用记录 MUST 只存请求/响应摘要与哈希；MUST NOT 存完整提示词或密钥，MUST NOT 在页面显示。记录 MUST 带店铺列；全局能力可为空；列表 MUST 支持按店筛选。

#### Scenario: 记录无全文

- **WHEN** 查看调用记录与详情
- **THEN** 只有摘要与哈希，没有完整提示词或密钥

### Requirement: 版本配置与只读边界

七个版本位 MUST 可配置，非法位名 MUST 拒绝，改后 MUST 生效且不需要发版。系统诊断 MUST 只读，MUST NOT 提供配置修改；模型台 MUST 是纯记录页，MUST NOT 提供「运行一次」类调试入口。

#### Scenario: 诊断页无编辑

- **WHEN** 打开系统诊断
- **THEN** 只有状态与事件，无配置编辑入口

#### Scenario: 模型台无运行入口

- **WHEN** 打开模型台
- **THEN** 只有记录与筛选，没有「运行一次」

### Requirement: 事件与错误原文

事件表 MUST 只追加；页面最近 50 条可过滤导出。平台与模型错误 MUST 原样呈现，MUST NOT 翻译或概括。

#### Scenario: 事件不可改

- **WHEN** 尝试更新或删除事件
- **THEN** 被拒

### Requirement: 连接器三态与健康五维

连接器 MUST 区分未配置、已配置、已配置但鉴权失败三态，MUST NOT 合并。健康快照 MUST 覆盖五维并带异常持续时间；MUST 定时采集，MUST NOT 只在打开页面时采集。

#### Scenario: 鉴权失败单列

- **WHEN** 凭据在但调不通
- **THEN** 显示「鉴权失败」，不显示「未配置」

#### Scenario: 快照持续

- **WHEN** 某维异常持续
- **THEN** 快照能看出开始时间与持续时间

### Requirement: 接口

接口 MUST 为 D9 §7.2 的 9 条；记录只读，不提供手工造记录；错误码 400/404/409/503。

#### Scenario: 无手工造记录

- **WHEN** 查找接口清单
- **THEN** 没有创建调用记录的公开入口
