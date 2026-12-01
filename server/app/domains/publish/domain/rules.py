"""B4 发布规则内核（R-01~R-16，纯函数）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

LOCAL_STATUSES = (
    "draft",
    "prechecked",
    "ready",
    "authorized",
    "publishing",
    "published",
    "to_verify",
    "missed",
    "failed",
    "archived",
)
REMOTE_STATUSES = ("not_submitted", "processing", "success", "failed", "to_verify")
CONTENT_TYPES = ("video", "image")
SOURCE_KINDS = ("production", "set", "manual")
CHANNELS = ("real", "sandbox", "browser")

LEVEL_BLOCK = "block"
LEVEL_CONFIRM = "confirm"

COPY_LIMITS = {"video": 2200, "image": 5000}
HASHTAG_MIN = 3
HASHTAG_MAX = 5
MUSIC_BASE = ("none", "auto", "original")
DISCLOSURES = ("none", "paid_partnership")
AI_LABELS = ("yes", "no")
PLATFORM_PRECHECK_TTL = timedelta(hours=24)
CONFLICT_ACCOUNT_MINUTES = 15
CONFLICT_ASSET_HOURS = 24

# 本地 12 项（顺序固定，不动态扩展）。
PRECHECK_ITEMS = (
    ("store_account", "店铺与发布账号都可用", LEVEL_BLOCK),
    ("product", "商品可挂", LEVEL_CONFIRM),
    ("media", "媒体存在且校验值一致", LEVEL_BLOCK),
    ("cover", "封面正确", LEVEL_CONFIRM),
    ("copy", "文案非空且不超长", LEVEL_BLOCK),
    ("hashtags", "话题 3–5 个", LEVEL_CONFIRM),
    ("music", "音乐已确认", LEVEL_BLOCK),
    ("disclosure", "商业披露", LEVEL_BLOCK),
    ("ai_label", "AI 标签", LEVEL_BLOCK),
    ("schedule", "时区/档位", LEVEL_BLOCK),
    ("conflict", "同账号 15 分钟 / 同素材 24 小时", LEVEL_BLOCK),
    ("duplicate", "同账号同素材未重复", LEVEL_BLOCK),
)

CONTENT_FIELDS = ("copy", "hashtags", "media", "music", "asset_key")
SCHEDULE_FIELDS = ("scheduled_at", "timezone")
OWNER_FIELDS = ("store_id", "account_id")


def _item(item_id: str, passed: bool, detail: str, fix: str) -> dict[str, Any]:
    label = next(label for key, label, _ in PRECHECK_ITEMS if key == item_id)
    level = next(level for key, _, level in PRECHECK_ITEMS if key == item_id)
    return {
        "id": item_id,
        "label": label,
        "level": level,
        "passed": passed,
        "detail": detail,
        "fix": "" if passed else fix,
    }


def hashtag_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.replace("#", " ").replace(",", " ").split()
    elif isinstance(value, Sequence):
        parts = [str(item) for item in value]
    else:
        return []
    return [part.strip() for part in parts if str(part).strip()]


def music_ok(value: Any) -> bool:
    text = str(value or "").strip()
    if text in MUSIC_BASE:
        return True
    return text.startswith("library:") and len(text) > len("library:")


def slot_aligned(value: datetime | None) -> bool:
    if value is None:
        return False
    return value.minute % 5 == 0 and value.second == 0 and value.microsecond == 0


def media_ok(media: Any) -> tuple[bool, str]:
    if not isinstance(media, Sequence) or isinstance(media, (str, bytes)) or len(media) == 0:
        return False, "没有媒体文件"
    for index, item in enumerate(media, start=1):
        if not isinstance(item, Mapping):
            return False, f"第 {index} 个媒体不是对象"
        if not item.get("present"):
            return False, f"第 {index} 个媒体文件缺失"
        if not item.get("checksum_ok"):
            return False, f"第 {index} 个媒体校验值不一致"
    return True, f"{len(media)} 个媒体校验通过"


def run_prechecks(ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    """本地 12 项逐项判定；待确认项失败不阻断（R-05 / AC-03）。"""
    items: list[dict[str, Any]] = []
    copy_text = str(ctx.get("copy") or "").strip()
    content_type = ctx.get("content_type")
    limit = COPY_LIMITS.get(str(content_type), COPY_LIMITS["video"])
    tags = hashtag_list(ctx.get("hashtags"))
    media_pass, media_detail = media_ok(ctx.get("media"))
    scheduled = ctx.get("scheduled_at")
    timezone = str(ctx.get("timezone") or "").strip()
    music = ctx.get("music")
    disclosure = ctx.get("disclosure")
    ai_label = ctx.get("ai_label")

    items.append(
        _item(
            "store_account",
            bool(ctx.get("store_ok")) and bool(ctx.get("account_ok")),
            "店铺启用 · 账号授权有效"
            if ctx.get("store_ok") and ctx.get("account_ok")
            else "店铺停用或账号未授权",
            "到配置管理启用店铺 / 重新授权发布账号",
        )
    )
    items.append(
        _item(
            "product",
            bool(ctx.get("product_id")),
            "已挂商品" if ctx.get("product_id") else "商品标签不可用",
            "补商品编号；不挂也能发，但不能假装已挂",
        )
    )
    items.append(_item("media", media_pass, media_detail, "补文件并重算校验值"))
    items.append(
        _item(
            "cover",
            bool(ctx.get("cover_ok")),
            "封面已确认" if ctx.get("cover_ok") else "封面待确认",
            "重新导出首帧 / 首图，不拿外链占位",
        )
    )
    items.append(
        _item(
            "copy",
            bool(copy_text) and len(copy_text) <= limit,
            f"{len(copy_text)} / {limit} 字" if copy_text else "文案为空",
            f"补文案，不超过 {limit} 字",
        )
    )
    items.append(
        _item(
            "hashtags",
            HASHTAG_MIN <= len(tags) <= HASHTAG_MAX,
            f"{len(tags)} 个话题",
            f"补到 {HASHTAG_MIN}–{HASHTAG_MAX} 个，不混平台专属标签",
        )
    )
    items.append(
        _item(
            "music",
            music_ok(music),
            f"音乐：{music}" if music else "未确认音乐",
            "选无 / 自动 / 原创，或从平台曲库选到具体曲目",
        )
    )
    items.append(
        _item(
            "disclosure",
            disclosure in DISCLOSURES,
            f"披露：{disclosure}" if disclosure else "未选择商业披露",
            "选 无 / 付费合作；真实链路不传参数，只本地留痕",
        )
    )
    items.append(
        _item(
            "ai_label",
            ai_label in AI_LABELS,
            f"AI 标签：{ai_label}" if ai_label else "未选择 AI 标签",
            "选 有 / 无；视频无平台字段，只能写进文案",
        )
    )
    items.append(
        _item(
            "schedule",
            slot_aligned(scheduled) and bool(timezone),
            f"{scheduled.isoformat() if scheduled else '未排期'} · {timezone or '未设时区'}",
            "排期对齐 TikTok 5 分钟档，并填目标时区",
        )
    )
    conflict = not ctx.get("conflict_15m") and not ctx.get("conflict_24h")
    conflict_detail = "无冲突"
    if ctx.get("conflict_15m"):
        conflict_detail = "同账号 15 分钟内已有计划"
    elif ctx.get("conflict_24h"):
        conflict_detail = "同素材 24 小时内已有计划"
    items.append(
        _item("conflict", conflict, conflict_detail, "换时段 / 账号 / 素材，不要改本地时间伪装")
    )
    items.append(
        _item(
            "duplicate",
            not ctx.get("duplicate"),
            "无重复" if not ctx.get("duplicate") else "同账号同素材已有计划",
            "新建草稿或换素材；已发布的计划不可改",
        )
    )
    return items


def precheck_passed(items: Sequence[Mapping[str, Any]]) -> bool:
    return not any(
        item.get("level") == LEVEL_BLOCK and not item.get("passed") for item in items
    )


def precheck_warnings(items: Sequence[Mapping[str, Any]]) -> int:
    return sum(
        1 for item in items if item.get("level") == LEVEL_CONFIRM and not item.get("passed")
    )


def invalidation_reasons(
    *,
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    precheck_changed: bool = False,
) -> list[str]:
    """R-11 唯一判定点：四类变动任一命中就退回待发。"""
    reasons: list[str] = []
    if any(old.get(field) != new.get(field) for field in CONTENT_FIELDS):
        reasons.append("内容已变更")
    if any(old.get(field) != new.get(field) for field in SCHEDULE_FIELDS):
        reasons.append("排期已变更")
    if any(old.get(field) != new.get(field) for field in OWNER_FIELDS):
        reasons.append("店铺或账号已变更")
    if precheck_changed:
        reasons.append("预检重跑后计划值变化")
    return reasons


def platform_precheck_expired(valid_until: datetime | None, now: datetime) -> bool:
    if valid_until is None:
        return True
    return valid_until <= now


def publish_succeeded(content_type: str) -> str:
    """沙箱：视频落已发布，图文落待核对（平台无状态接口）。"""
    return "published" if content_type == "video" else "to_verify"


def missed_or_publish(scheduled_at: datetime | None, now: datetime, grace_seconds: int = 60) -> str:
    """扫描时：跨过排期超过宽限 = 漏发；刚过点 = 正常发布。"""
    if scheduled_at is None:
        return "missed"
    if (now - scheduled_at).total_seconds() > grace_seconds:
        return "missed"
    return "publish"
