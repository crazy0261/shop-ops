"""B3 内容生产规则内核（R-01~R-09，纯函数）。

对应 D4 §5：采集边界、版权四态、非公开字段、三重去重、配额与四类计数。
阈值 8 / 2 秒 / 3 条是常量，接口与页面都不提供调整入口（R-08）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

# R-08：阈值写死，任何人不得从界面或接口修改。
FINGERPRINT_MAX_DISTANCE = 8
DURATION_MAX_DIFF_SEC = Decimal("2")
QUOTA_MAX_PER_AUTHOR_TEMPLATE = 3

# R-01：目标一行一个、最多 5 个；每个抓 50 默认、最多 200。
MAX_TARGETS = 5
DEFAULT_PER_TARGET = 50
MAX_PER_TARGET = 200

COPYRIGHTS = ("unknown", "reference", "authorized", "own")
COPYRIGHT_NOTE_REQUIRED = ("authorized", "own")

# R-07：四类计数必须分开，不能合成一个「重复 N」。
STATUS_KEPT = "kept"
STATUS_DUPLICATE = "duplicate"
STATUS_QUOTA_DROPPED = "quota_dropped"
STATUS_DEGRADED = "degraded"
COUNT_KEYS = (STATUS_KEPT, STATUS_DUPLICATE, STATUS_QUOTA_DROPPED, STATUS_DEGRADED)

# R-09：封面三态，缺封面不补占位图。
COVER_OFFICIAL = "official"
COVER_TEMPORARY = "temporary"
COVER_MISSING = "missing"
COVER_STATES = (COVER_OFFICIAL, COVER_TEMPORARY, COVER_MISSING)
COVER_LABELS = {
    COVER_OFFICIAL: "官方封面",
    COVER_TEMPORARY: "临时首帧（非官方封面）",
    COVER_MISSING: "缺封面",
}

# R-04：Instagram 的收藏与分享不公开，留空而不是填 0。
INS_NON_PUBLIC_METRICS = ("favorites", "shares")


class RuleViolation(ValueError):
    """规则拒绝；调用方转成 400/422，不静默截断。"""


@dataclass(frozen=True)
class SampleFacts:
    """参与去重的样本事实；指标缺失一律 None，绝不用 0 顶替。"""

    fingerprint: str | None
    duration_sec: Decimal | float | None
    author: str | None = None
    template: str | None = None
    likes: int | None = None
    views: int | None = None
    metrics: Mapping[str, object] = field(default_factory=dict)


# --------------------------------------------------------------------------
# R-01 采集表单边界
# --------------------------------------------------------------------------
def parse_targets(raw: str) -> list[str]:
    """目标一行一个；超过 5 个直接拒绝，不静默截断。"""
    targets = [line.strip() for line in raw.splitlines() if line.strip()]
    if not targets:
        raise RuleViolation("至少填一个采集目标")
    if len(targets) > MAX_TARGETS:
        raise RuleViolation(f"采集目标最多 {MAX_TARGETS} 个，当前 {len(targets)} 个")
    return targets


def normalize_per_target(value: int | None) -> int:
    """每个目标抓多少：默认 50，范围 1–200。"""
    if value is None:
        return DEFAULT_PER_TARGET
    if value < 1 or value > MAX_PER_TARGET:
        raise RuleViolation(f"每个目标抓取条数必须在 1–{MAX_PER_TARGET} 之间")
    return value


def meets_min_likes(likes: int | None, minimum: int | None) -> bool:
    """「至少赞含等于」：likes >= minimum；指标缺失不能当作满足。"""
    if minimum is None:
        return True
    if likes is None:
        return False
    return likes >= minimum


# --------------------------------------------------------------------------
# R-02 未连接不可采集
# --------------------------------------------------------------------------
def collect_blocked_reason(*, connected: bool) -> str | None:
    if not connected:
        return "未连接采集账号：先点「连小号」再采集"
    return None


# --------------------------------------------------------------------------
# R-03 版权四态
# --------------------------------------------------------------------------
def validate_copyright(copyright: str, note: str | None) -> None:
    if copyright not in COPYRIGHTS:
        raise RuleViolation("版权只能是 未知 / 仅参考 / 已授权 / 自有")
    if copyright in COPYRIGHT_NOTE_REQUIRED and not (note or "").strip():
        raise RuleViolation("选择「已授权 / 自有」必须写备注")


# --------------------------------------------------------------------------
# R-04 不公开字段不编
# --------------------------------------------------------------------------
def sanitize_metrics(
    channel: str, metrics: Mapping[str, object]
) -> tuple[dict[str, object], list[str]]:
    """返回（可入库指标, 缺失字段）。

    Instagram 的收藏与分享不公开，统一置 None 并记入缺失；任何渠道的 None
    都算「指标待补」，不允许用 0 冒充。
    """
    cleaned: dict[str, object] = dict(metrics)
    missing: list[str] = []
    if channel == "ins":
        for key in INS_NON_PUBLIC_METRICS:
            cleaned[key] = None
            missing.append(key)
    for key, value in cleaned.items():
        if value is None and key not in missing:
            missing.append(key)
    return cleaned, sorted(dict.fromkeys(missing))


# --------------------------------------------------------------------------
# R-05 三重去重：指纹距离 ≤8 且 时长差 ≤2 秒 且 同作者（作者空跳过）
# --------------------------------------------------------------------------
def fingerprint_distance(left: str | None, right: str | None) -> int | None:
    """pHash 汉明距离；任一为空返回 None（无法比较）。"""
    if left is None or right is None:
        return None
    left_norm = left.strip().lower()
    right_norm = right.strip().lower()
    if not left_norm or not right_norm:
        return None
    try:
        return (int(left_norm, 16) ^ int(right_norm, 16)).bit_count()
    except ValueError:
        # 非十六进制指纹退化为逐字符差异计数，仍然只用于 ≤8 的比较。
        if len(left_norm) != len(right_norm):
            return max(len(left_norm), len(right_norm))
        return sum(1 for a, b in zip(left_norm, right_norm) if a != b)


def _decimal(value: Decimal | float | int | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def duration_close(left: Decimal | float | None, right: Decimal | float | None) -> bool:
    """时长差 ≤2 秒；任一缺失无法确认，按「不重复」处理。"""
    left_value = _decimal(left)
    right_value = _decimal(right)
    if left_value is None or right_value is None:
        return False
    return abs(left_value - right_value) <= DURATION_MAX_DIFF_SEC


def same_author(left: str | None, right: str | None) -> bool:
    """同作者；任一作者为空则跳过该条件（视为通过）。"""
    left_norm = (left or "").strip()
    right_norm = (right or "").strip()
    if not left_norm or not right_norm:
        return True
    return left_norm == right_norm


def is_duplicate(candidate: SampleFacts, existing: SampleFacts) -> bool:
    """R-05：三者同时命中才算重复；只命中一两条不算。"""
    distance = fingerprint_distance(candidate.fingerprint, existing.fingerprint)
    if distance is None or distance > FINGERPRINT_MAX_DISTANCE:
        return False
    if not duration_close(candidate.duration_sec, existing.duration_sec):
        return False
    return same_author(candidate.author, existing.author)


def dedupe_status(candidate: SampleFacts, kept: Sequence[SampleFacts]) -> str:
    """R-05 / R-07：先判缺指纹（降级），再判三重去重。"""
    if not (candidate.fingerprint or "").strip():
        return STATUS_DEGRADED
    if any(is_duplicate(candidate, other) for other in kept):
        return STATUS_DUPLICATE
    return STATUS_KEPT


# --------------------------------------------------------------------------
# R-06 配额：同作者 + 同模板最多保留最优 3 条
# --------------------------------------------------------------------------
def _metric_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def rank_key(sample: SampleFacts) -> tuple[int, int]:
    """「最优」按点赞、再看播放；缺失指标排在有值之后，但绝不当成 0 入库。"""
    likes = sample.likes if sample.likes is not None else _metric_int(sample.metrics.get("likes"))
    views = sample.views if sample.views is not None else _metric_int(sample.metrics.get("views"))
    return (
        likes if likes is not None else -1,
        views if views is not None else -1,
    )


def quota_key(sample: SampleFacts) -> tuple[str, str] | None:
    """配额分组键：同作者 + 同模板；任一为空不参与配额。"""
    author = (sample.author or "").strip()
    template = (sample.template or "").strip()
    if not author or not template:
        return None
    return author, template


def apply_quota(samples: Sequence[SampleFacts]) -> list[str]:
    """对一批「已保留」样本给出 kept / quota_dropped，按组保留最优 3 条。

    返回值与入参顺序一一对应；被剔除的只是标记，原件仍在（R-06）。
    """
    statuses = [STATUS_KEPT for _ in samples]
    groups: dict[tuple[str, str], list[int]] = {}
    for index, sample in enumerate(samples):
        key = quota_key(sample)
        if key is not None:
            groups.setdefault(key, []).append(index)
    for indexes in groups.values():
        if len(indexes) <= QUOTA_MAX_PER_AUTHOR_TEMPLATE:
            continue
        ordered = sorted(indexes, key=lambda i: rank_key(samples[i]), reverse=True)
        for index in ordered[QUOTA_MAX_PER_AUTHOR_TEMPLATE:]:
            statuses[index] = STATUS_QUOTA_DROPPED
    return statuses


def count_statuses(statuses: Sequence[str]) -> dict[str, int]:
    """R-07 四类计数；未知状态直接报错，避免悄悄漏计。"""
    counts = {key: 0 for key in COUNT_KEYS}
    for status in statuses:
        if status not in counts:
            raise RuleViolation(f"未知的样本状态：{status}")
        counts[status] += 1
    return counts


# --------------------------------------------------------------------------
# R-09 封面三态
# --------------------------------------------------------------------------
def cover_state(*, official: bool, temporary_frame: bool) -> str:
    """官方封面 > 临时首帧 > 缺封面；没有文件就是缺封面，不补占位图。"""
    if official:
        return COVER_OFFICIAL
    if temporary_frame:
        return COVER_TEMPORARY
    return COVER_MISSING


def cover_label(state: str) -> str:
    return COVER_LABELS.get(state, COVER_LABELS[COVER_MISSING])


def cover_url(state: str, url: str | None) -> str | None:
    """缺封面时返回 None，绝不返回占位图地址。"""
    if state == COVER_MISSING or not url:
        return None
    return url


# --------------------------------------------------------------------------
# R-10~R-15 图组
# --------------------------------------------------------------------------
QA_ITEMS = ("subject", "size_ratio", "text", "material", "compliance", "product_match")
QA_LABELS = {
    "subject": "主体正确",
    "size_ratio": "尺寸比例",
    "text": "文字无错",
    "material": "材质可信",
    "compliance": "合规无违禁",
    "product_match": "与商品一致",
}

SET_STATUSES = ("select", "generate", "qa", "handoff", "blocked")
MAX_REGION_RATIO = Decimal("45")


def validate_qa(qa: Mapping[str, object] | None, reviewer: str | None) -> list[str]:
    """R-13：六项逐项勾选 + 复核人必填；返回未满足项（中文）。"""
    problems: list[str] = []
    values = qa or {}
    for key in QA_ITEMS:
        if values.get(key) is not True:
            problems.append(f"QA 未通过：{QA_LABELS[key]}")
    if not (reviewer or "").strip():
        problems.append("复核人必填")
    return problems


def qa_passed(qa: Mapping[str, object] | None, reviewer: str | None) -> bool:
    return not validate_qa(qa, reviewer)


def is_placeholder_asset(qa: Mapping[str, object] | None) -> bool:
    """R-12：占位图只能看，不能作父图、不能进组。"""
    return bool((qa or {}).get("placeholder"))


def region_within_limit(ratio: Decimal | float | None) -> bool:
    """R-15：局部改图区域面积 ≤45%。"""
    if ratio is None:
        return True
    try:
        value = Decimal(str(ratio))
    except (InvalidOperation, ValueError):
        return False
    return Decimal("0") <= value <= MAX_REGION_RATIO


def product_signature(facts: Mapping[str, object]) -> str:
    """风格线程绑定的商品事实指纹；档案变一次，线程就 stale（R-11）。"""
    import hashlib
    import json

    encoded = json.dumps(dict(facts), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:32]


THREAD_ACTIVE = "active"
THREAD_STALE = "stale"
THREAD_MISSING = "missing"


def thread_state(thread: Mapping[str, object] | None, current_signature: str) -> str:
    if not thread:
        return THREAD_MISSING
    if str(thread.get("product_signature") or "") != current_signature:
        return THREAD_STALE
    return THREAD_ACTIVE


# --------------------------------------------------------------------------
# R-14 / R-16 建组与交接
# --------------------------------------------------------------------------
def build_set_problems(
    *,
    asset_count: int,
    passed_count: int,
    copyright: str,
    copyright_note: str | None,
    placeholder_count: int = 0,
) -> list[str]:
    """R-14：≥2 张过 QA + 确认版权；占位图一律不能进组。"""
    problems: list[str] = []
    if asset_count < 2:
        problems.append("至少 2 张通过 QA 的成品才能建组")
    if passed_count < asset_count:
        problems.append(f"还有 {asset_count - passed_count} 张未通过六项 QA")
    if placeholder_count:
        problems.append("占位图不能进组")
    if copyright not in ("authorized", "own"):
        problems.append("先确认图组版权（自有 / 已授权）")
    elif not (copyright_note or "").strip():
        problems.append("选择「已授权 / 自有」必须写备注")
    return problems


HANDOFF_WHITELIST_CLOSED = "browser"
HANDOFF_WHITELIST_OPEN = "real"


def handoff_conditions(
    *,
    asset_count: int,
    passed_count: int,
    copyright: str,
    has_store: bool,
    whitelist_open: bool,
) -> dict:
    """R-16 五条置灰条件由后端返回；白名单未开不是阻断，而是强制浏览器交接。"""
    conditions = [
        {
            "key": "assets",
            "label": "至少 2 张通过 QA 的成品才能建组并交接",
            "ok": asset_count >= 2,
        },
        {
            "key": "qa",
            "label": f"还有 {asset_count - passed_count} 张未通过六项 QA"
            if passed_count < asset_count
            else "全部成品已过六项 QA",
            "ok": passed_count >= asset_count and asset_count > 0,
        },
        {
            "key": "copyright",
            "label": "版权已确认（自有 / 已授权）"
            if copyright in ("authorized", "own")
            else "先确认图组版权（自有 / 已授权）",
            "ok": copyright in ("authorized", "own"),
        },
        {
            "key": "store",
            "label": "已选择店铺" if has_store else "先在上方选择店铺",
            "ok": has_store,
        },
        {
            "key": "whitelist",
            "label": "图文发布白名单未开通，只能走浏览器交接单"
            if not whitelist_open
            else "图文发布白名单已开通",
            "ok": whitelist_open,
            "blocking": False,
        },
    ]
    blocking = [item for item in conditions if not item["ok"] and item.get("blocking", True)]
    return {
        "conditions": conditions,
        "blocking": blocking,
        "channel": HANDOFF_WHITELIST_OPEN if whitelist_open else HANDOFF_WHITELIST_CLOSED,
    }


# --------------------------------------------------------------------------
# R-17 视频八段（D4 §4.2）
# --------------------------------------------------------------------------
STAGES = (
    "direction",
    "prompt",
    "qc",
    "generate",
    "return",
    "diagnose",
    "publish",
    "blocked",
)
ALLOWED_RATIOS = ("9:16", "1:1", "16:9")
MIN_SHORT_EDGE = 540
MIN_LONG_EDGE = 960
MAX_DURATION_DIFF_SEC = Decimal("2")
WATERMARK_STATES = ("none", "has", "unverified")


def video_return_problems(
    *,
    duration_sec,
    expected_sec,
    width: int,
    height: int,
    ratio: str,
    watermark: str,
) -> list[str]:
    """R-17 回传五项校验；未核验水印不放行。"""
    problems: list[str] = []
    duration = _decimal(duration_sec)
    expected = _decimal(expected_sec)
    if duration is None or expected is None:
        problems.append("时长待补，不能判定")
    elif abs(duration - expected) > MAX_DURATION_DIFF_SEC:
        problems.append(
            f"时长差 {abs(duration - expected)} 秒，超出 ±2 秒"
        )
    short_edge = min(width, height)
    long_edge = max(width, height)
    if short_edge < MIN_SHORT_EDGE:
        problems.append(f"短边 {short_edge}，低于 {MIN_SHORT_EDGE}")
    if long_edge < MIN_LONG_EDGE:
        problems.append(f"长边 {long_edge}，低于 {MIN_LONG_EDGE}")
    if ratio not in ALLOWED_RATIOS:
        problems.append(f"比例 {ratio} 不在 9:16 / 1:1 / 16:9 之内")
    if watermark not in WATERMARK_STATES:
        problems.append("水印只能是 无 / 有 / 未核验")
    elif watermark == "unverified":
        problems.append("水印未核验，不能进发布")
    return problems


def rework_after_failure(rework_count: int) -> tuple[str, int, str | None]:
    """R-17：第一次返工回生成，第二次返工置阻断，不能清零。"""
    next_count = rework_count + 1
    if next_count >= 2:
        return "blocked", 2, "两次返工仍不过，已阻断；需人工新建单重做"
    return "generate", next_count, None
