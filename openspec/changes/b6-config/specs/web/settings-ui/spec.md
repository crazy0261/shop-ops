# Spec Delta

## Purpose

规定店铺配置、发布账号与插件配置三页与原型的一致性，以及掩码、删除置灰与切店展示口径。

## ADDED Requirements

### Requirement: 三页 1:1 照原型

`stores.html`、`store-accounts.html`、`plugins.html` MUST 以 `app/ui-v0.2/` 下同名文件为唯一界面蓝本：版式、区块顺序、列数、文案与交互 MUST 一致；MUST 复用壳层与 `:root` 色值，MUST NOT 自造组件或另起配色。

#### Scenario: 店铺页结构

- **WHEN** 打开店铺配置
- **THEN** 提示条、工具栏、7 列列表、新增编辑抽屉与删除确认按原型出现

### Requirement: 只显掩码

页面 MUST 只显示后端返回的掩码；MUST NOT 提供「显示明文」或「复制明文」入口；编辑抽屉 MUST 不回显密钥。

#### Scenario: 无明文入口

- **WHEN** 查看或编辑店铺
- **THEN** 只能看到掩码，没有查看/复制明文按钮

### Requirement: 删除置灰与测试店

有业务数据的店 MUST 删除按钮置灰并显示原因；测试店 MUST 无删除按钮；页面 MUST NOT 自行判断能否删除，原因来自后端。

#### Scenario: 有数据不可删

- **WHEN** 店铺有 Listing
- **THEN** 删除按钮置灰并显示原因

### Requirement: 账号与插件展示

账号页 MUST 显示 6 列与授权三态；配额缺失 MUST 显示「待补」。插件页 MUST 固定三条；三条配满后「新增」置灰。

#### Scenario: 插件固定三条

- **WHEN** 三个插件都已配置
- **THEN** 「新增」置灰，没有第四条
