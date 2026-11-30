"""B9 能力注册表：32 类，只登记不推断（R-05）。"""

from __future__ import annotations

CAPABILITIES: tuple[str, ...] = (
    "文本抽取",
    "文本文案",
    "文本翻译",
    "文本审核",
    "视觉描述",
    "视觉文字识别",
    "视觉对比",
    "图像生成",
    "图像编辑",
    "图像超分",
    "视频生成",
    "视频分析",
    "视频分镜",
    "语音合成",
    "语音识别",
    "文本分类",
    "文本复核",
    "视觉打标",
    "视觉质检",
    "发布文案",
    "资金解释",
    "选品评分",
    "Listing 标题",
    "Listing 卖点",
    "视频脚本",
    "图像提示词",
    "视频提示词",
    "内容质检",
    "经营诊断",
    "经营日报",
    "类目匹配",
    "合规检查",
)

if len(CAPABILITIES) != 32 or len(set(CAPABILITIES)) != 32:
    raise ValueError("能力注册表必须是 32 个不重复的值")

_CAPABILITY_SET = frozenset(CAPABILITIES)


def is_registered(capability: str) -> bool:
    return capability in _CAPABILITY_SET
