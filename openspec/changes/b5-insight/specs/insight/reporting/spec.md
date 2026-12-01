# Spec Delta

## Purpose

按店生成 T-1 经营日报：同一口径的商品集合、真实基线天数、七条异常规则、可溯源诊断与最多三条动作建议。

## ADDED Requirements

### Requirement: 日报固定 T-1

日报 MUST 固定为昨天；请求当天 MUST 直接拒绝并说明。无指标时 MUST 生成 `no_data` 日报并给正确文案，MUST NOT 用占位数字或估算。

#### Scenario: 请求当天被拒

- **WHEN** 请求生成今天的数据
- **THEN** 返回拒绝，不生成日报

#### Scenario: 无数据日报

- **WHEN** 昨天没有任何指标
- **THEN** 生成 no_data 日报，文案说明不估算

### Requirement: 缺失不估算

任一指标抓不到 MUST 留空并标「数据缺失」；MUST NOT 用 0、上期值或均值补齐，MUST NOT 让环比变成 −100%。

#### Scenario: 缺广告花费

- **WHEN** 某商品缺广告花费
- **THEN** 该值为 null，页面显示缺失，不显示 0

### Requirement: 同口径基线与基线天数

环比 MUST 只在「T-1 有值的同一批商品」两侧计算；基线期缺值天数 MUST 不进分母；缺值商品 MUST 两侧都不进。基线均值 MUST 用时窗内真正有数据的天数；商品数或天数为 0 MUST 显示「无基线」，MUST NOT 硬算。响应 MUST 带基线元信息（商品数、有值天数、窗口天数）。

#### Scenario: 商品集合变化不算下滑

- **WHEN** 昨天 10 个商品、今天 8 个有值
- **THEN** 环比只在 8 个商品上算，不出现假下滑

#### Scenario: 基线缺 2 天

- **WHEN** 前 7 天中有 2 天缺值
- **THEN** 分母为 5，页面显示「基线天数 5」

#### Scenario: 缺值商品两侧排除

- **WHEN** 某商品 T-1 有值但基线期缺值
- **THEN** 该商品不进基线，也不进对比

### Requirement: 七条异常规则

诊断规则码 MUST 固定为七条：GMV 环比下滑（≤−20%，高）、退款率偏高（≥5%，高）、花钱没出单（广告花费 ≥+50% 且订单 ≤+5%，高）、曝光下滑（≤−30%，中）、指标缺失（中）、GMV 异常上涨（≥+50%，低）、无数据（高）。MUST NOT 临时新增规则码；级别 MUST 只有高 / 中 / 低。

#### Scenario: 每条规则可触发

- **WHEN** 构造对应异常
- **THEN** 命中固定规则码与正确级别

### Requirement: 诊断方向与溯源

诊断 MUST 只给方向（「今天该看什么」），MUST NOT 出现承诺式文案。每条诊断 MUST 带指标、当前值、基线值、变化、源行标识；缺任一项 MUST NOT 出诊断。溯源 MUST 能展开当前行与基线行。

#### Scenario: 承诺式文案视为缺陷

- **WHEN** advice 出现「照做就能涨」类承诺
- **THEN** 判为缺陷

#### Scenario: 溯源字段齐全

- **WHEN** 打开任一诊断
- **THEN** 指标、当前值、基线值、变化、源行都可查

### Requirement: 今日三件事

今日三件事 MUST 按严重度排序，最多三条；不足三条 MUST 少给，MUST NOT 凑数。每条 MUST 带动作、责任、为什么、指标依据与溯源；常规动作 MUST 标「常规动作」。MUST NOT 把诊断原样抄成动作。

#### Scenario: 只有一条异常

- **WHEN** 当天只命中一条高优先级规则
- **THEN** 三件事只给一条

### Requirement: 生成幂等与启动回填

日报 MUST 按（店铺, 日期）唯一；同日重算 MUST 覆盖同日，MUST NOT 产生第二份。启动回填 MUST 只回填最近 3 天且幂等；超过 3 天 MUST NOT 自动补。

#### Scenario: 同日重算三次

- **WHEN** 对同一天重算三次
- **THEN** 只有一份日报，KPI 一致

#### Scenario: 第 4 天不回填

- **WHEN** 启动时缺口已超过 3 天
- **THEN** 不自动生成该日日报

### Requirement: 按店、归因与求和口径

日报 MUST 按当前店铺生成，切店 MUST 整体切换，MUST NOT 跨店合并。广告归因 GMV MUST 只作参考，MUST NOT 进入收入或利润。店铺级指标 MUST 优先取平台店铺总数；商品级用于归因与下钻，两者差额 MUST 可解释，MUST NOT 悄悄用求和替代。

#### Scenario: 归因不入收入

- **WHEN** 查看日报收入行
- **THEN** 使用结算/平台收入口径，ad_gmv 不出现在收入中

### Requirement: 接口

接口 MUST 为 D7 §7.2 的 9 条；缺失 MUST 返回 null + 缺口类型，不返回 0；错误码 400/404/409/422/503。

#### Scenario: 接口缺值

- **WHEN** 指标缺失时读取
- **THEN** 返回 null 与缺口类型，不返回 0
