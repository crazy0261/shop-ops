# Spec Delta

## Purpose

管理店铺、发布账号、插件与凭据：一店一国、别名唯一、凭据只存密文、有业务数据的店不可删，并把切店上下文交给壳层。

## ADDED Requirements

### Requirement: 国家必填与别名唯一

店铺 MUST 填国家；同一国家 MUST 允许多家店。别名 MUST ≤12 字且全库唯一（忽略大小写，含停用店）；重复 MUST 拒绝并标红。`cfg_stores` 已存在，MUST 用迁移补约束，MUST NOT drop 重建，旧数据 MUST 保留。

#### Scenario: 同国多店

- **WHEN** 在同一国家新建第二家店
- **THEN** 保存成功

#### Scenario: 别名重复被拒

- **WHEN** 使用已停用店用过的别名
- **THEN** 返回 409，标红

### Requirement: 凭据只存密文与掩码

凭据 MUST 只存密文与后端生成的掩码；接口与页面 MUST NOT 提供查看明文、复制明文；导出 MUST 只出掩码。读取凭据 MUST 写审计（谁、何时、用途），MUST NOT 记录值。编辑时留空 MUST 表示不修改。

#### Scenario: 编辑不回显

- **WHEN** 打开店铺编辑抽屉
- **THEN** 密钥字段为空，保存时未填不覆盖

#### Scenario: 导出只有掩码

- **WHEN** 导出店铺或插件配置
- **THEN** 密钥列全部为掩码

### Requirement: 删除限制与不级联

有 Listing、发布计划、资金记录（成本卡/结算单/分录）或指标/日报的店 MUST 只能停用；空店可删；删除 MUST NOT 级联其他业务数据；测试店 MUST 不可删。接口 MUST 返回 409，页面 MUST 同时置灰按钮并给原因（双保险）。删除前 MUST 在同一事务内复查四类业务数据。

#### Scenario: 有 Listing 的店不可删

- **WHEN** 该店存在任一 Listing 时调用删除
- **THEN** 返回 409，列表按钮置灰

#### Scenario: 测试店不可删

- **WHEN** 对测试店调用删除
- **THEN** 接口 409，页面无删除按钮

### Requirement: 两套凭据与插件三条

店铺凭据与创作者凭据 MUST 分表分字段；店铺令牌 MUST NOT 用于发内容。插件 MUST 固定为 1688 / 达人精灵 / DesignKit 三条，每条唯一；MUST 只可新增与修改，MUST NOT 删除；三条配满后 MUST 不允许新增第四条；保存 MUST 按字段白名单校验。

#### Scenario: 第四条插件被拒

- **WHEN** 尝试新增第四种插件
- **THEN** 被拒，页面「新增」置灰

#### Scenario: 白名单外字段被拒

- **WHEN** 插件配置塞入白名单外字段
- **THEN** 返回 422

### Requirement: 发布账号归属

账号 MUST 挂在店铺下；平台号 MUST 以 `@` 开头；同店同平台号 MUST 唯一；授权状态 MUST 为已授权 / 已失效 / 未授权三值；配额 MUST 原样存平台文本，缺失显示「待补」。

#### Scenario: 同店同号重复被拒

- **WHEN** 同一店铺添加重复平台号
- **THEN** 返回 409

### Requirement: 切店与记忆

切店 MUST 不换库只换过滤，原地全量重载，清除上一店选中对象；详情对象不属于新店 MUST 退回列表。当前店 MUST 记在本机；停用店 MUST 不出现在选择器；本机记住的店已停用 MUST 回落到第一条启用店。无店铺时依赖店铺的接口 MUST 返回 400 并给原因。

#### Scenario: 切店清选中

- **WHEN** 在详情页切换店铺
- **THEN** 原地重载，上一店选中对象被清除

#### Scenario: 停用店不可选

- **WHEN** 店铺被停用
- **THEN** 选择器不再出现该店

### Requirement: 授权与加密

授权地址 MUST 为合法链接；带 `state` 时 MUST 提示可直接授权。凭据 MUST 使用信封加密，主密钥 MUST 环境注入；MUST NOT 明文落库。店铺与凭据 MUST 同事务保存；轮换 MUST 只写不读。

#### Scenario: 非法链接被拒

- **WHEN** 授权地址不是合法链接
- **THEN** 返回 422

#### Scenario: 轮换不回显旧值

- **WHEN** 轮换凭据
- **THEN** 只返回新掩码，不返回旧密文

### Requirement: 接口

接口 MUST 为 D8 §7.2 的 12 条；AC-06 所需的删除 MUST 由 `DELETE /settings/stores/{id}` 提供（§7.2 已记录的清单缺口）。错误码 400/404/409/422/503。

#### Scenario: 缺店铺的接口

- **WHEN** 无店铺上下文调用需店铺的接口
- **THEN** 返回 400 并给原因
