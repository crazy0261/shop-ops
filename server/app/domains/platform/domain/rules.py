"""B9 平台与模型规则内核（R-01~R-13，纯函数）。"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence

CAPABILITIES = (
    "文本抽取", "文本文案", "文本翻译", "文本审核",
    "视觉描述", "视觉文字识别", "视觉对比",
    "图像生成", "图像编辑", "图像超分",
    "视频生成", "视频分析", "视频分镜",
    "语音合成", "语音识别",
    "文本分类", "文本复核",
    "视觉打标", "视觉质检",
    "发布文案", "资金解释", "选品评分",
    "Listing 标题", "Listing 卖点",
    "视频脚本", "图像提示词", "视频提示词",
    "内容质检", "经营诊断", "经营日报",
    "类目匹配", "合规检查",
)
CONNECTOR_KINDS = ("ali1688", "daren", "designkit", "model")
CONNECTOR_STATUSES = ("configured", "not_configured", "auth_failed")
HEALTH_DIMENSIONS = ("db", "queue", "external", "model", "disk")
VERSION_SLOTS = ("api", "web", "worker", "scheduler", "schema", "model", "content")
CALL_STATUSES = ("success", "failed", "mock", "manual")
SWITCH_REASONS = ("error", "rate_limit", "timeout")
SWITCH_REASON_LABELS = {"error": "报错", "rate_limit": "限流", "timeout": "超时"}
MAX_CONSECUTIVE_FAILURES = 3


class PlatformError(ValueError):
    pass


class ModelTimeout(TimeoutError):
    pass


class ModelRateLimited(RuntimeError):
    pass


def require_capability(capability: str) -> str:
    if capability not in CAPABILITIES:
        raise PlatformError(f"能力未注册：{capability}")
    return capability


def require_slot(slot: str) -> str:
    if slot not in VERSION_SLOTS:
        raise PlatformError("版本位只能是：" + "、".join(VERSION_SLOTS))
    return slot


def switch_reason_for(exc: BaseException) -> str | None:
    """R-02：只有报错 / 限流 / 超时切备用；业务失败不切。"""
    if isinstance(exc, ModelTimeout) or isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ModelRateLimited):
        return "rate_limit"
    if isinstance(exc, (ConnectionError, OSError)):
        return "error"
    if isinstance(exc, (ValueError, KeyError)):
        return None
    return "error"


def consecutive_failures(statuses: Sequence[str]) -> int:
    """从最新往回数连续失败次数（mock/success 会打断）。"""
    count = 0
    for status in statuses:
        if status in ("failed", "manual"):
            count += 1
        else:
            break
    return count


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def summarize(text: str, limit: int = 120) -> str:
    compact = " ".join(str(text).split())
    return compact[:limit]


def allowed_page_size(value: int) -> bool:
    return value in (50, 100, 200)


def anomaly_run(snapshots: Sequence[Mapping], dimension: str) -> dict:
    """从最新往回找同一维度的连续异常，给出开始时间与持续时长。"""
    rows = [row for row in snapshots if row["dimension"] == dimension]
    rows.sort(key=lambda row: row["captured_at"], reverse=True)
    run: list[Mapping] = []
    for row in rows:
        if row["value"] == "ok":
            break
        run.append(row)
    if not run:
        return {"dimension": dimension, "value": "ok", "since": None, "minutes": 0, "detail": None}
    latest = run[0]
    since = run[-1]["captured_at"]
    minutes = max(0, int((latest["captured_at"] - since).total_seconds() // 60))
    return {
        "dimension": dimension,
        "value": latest["value"],
        "since": since.isoformat(),
        "minutes": minutes,
        "detail": latest["detail"],
    }
