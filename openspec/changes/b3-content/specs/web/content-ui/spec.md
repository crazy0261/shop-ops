# Spec Delta

## Purpose

规定 ins 采集台、TikTok 采集台与美图工作室三页与原型的一致性，以及禁用态、计数、封面与八段展示口径。

## ADDED Requirements

### Requirement: 三页 1:1 照原型

`collect-ins.html`、`collect-tiktok.html`、`studio.html` MUST 以 `app/ui-v0.2/` 下同名文件为唯一界面蓝本：版式、区块顺序、列数、文案与交互 MUST 一致；MUST 复用原型壳层与 `assets/shell.css` 的 `:root` 色值，MUST NOT 自造组件或另起配色。

#### Scenario: ins 台结构一致

- **WHEN** 打开 ins 采集台
- **THEN** 统计卡、四页签、三视图切换与采集表单按原型顺序出现

#### Scenario: 工作室结构一致

- **WHEN** 打开美图工作室
- **THEN** 侧栏九分区、五段步骤条、右侧画布、QA 弹层与视频八段都在

### Requirement: 未连接禁用且不造假

ins 未连小号或 TikTok 通道未连时，采集按钮 MUST 禁用并显示原因；页面 MUST NOT 展示演示样本或伪造指标。

#### Scenario: 未连接按钮禁用

- **WHEN** 小号未连接
- **THEN** 「开始采集」禁用并显示原因，列表为空态

### Requirement: 四类计数与固定阈值

采集结果 MUST 分列保留、判重命中、配额剔除、降级四类计数；页面 MUST NOT 把降级计入已去重。页面 MUST NOT 提供距离、时长或配额阈值的调整控件。

#### Scenario: 四类计数分开显示

- **WHEN** 跑完一次去重
- **THEN** 页面分别显示四类数量，降级单列

#### Scenario: 无阈值调整

- **WHEN** 查看采集设置
- **THEN** 没有 8 / 2 秒 / 3 条的调整入口

### Requirement: 封面与占位展示

缺封面 MUST 显示「缺封面」，MUST NOT 用占位图顶替。无模型密钥时输出 MUST 标「占位」，MUST NOT 显示 QA 通过或允许进组。

#### Scenario: 占位不盖章

- **WHEN** 批次只有占位图
- **THEN** 页面显示占位标记，QA 与进组按钮不可用

### Requirement: 交接置灰与视频八段展示

图组交接的五条置灰条件 MUST 由后端返回并由页面逐条渲染原因。视频生产 MUST 展示八段进度、当前段与阻断原因；水印「未核验」MUST 显示为未核验，MUST NOT 渲染成无水印。

#### Scenario: 置灰给原因

- **WHEN** 图组只有 1 张成品
- **THEN** 交接按钮置灰并显示「至少 2 张通过 QA 的成品才能建组并交接」

#### Scenario: 未核验水印

- **WHEN** 回传成片水印为未核验
- **THEN** 页面显示「水印未核验」，不允许进入发布
