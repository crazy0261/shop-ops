"""B1 规则内核 R-01~R-12：纯函数，不连库、不 import 框架。"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.domains.sourcing.domain.states import CANDIDATE_DECISIONS, SOURCE_TYPES

EXTERNAL_ID_PATTERN = re.compile(r"^[0-9]{5,20}$")
MAX_OFFERS_PER_BATCH = 50
MAX_VARIANTS = 20
COMPLETENESS_WARN_BELOW = 90

SUPPLIER_WEIGHTS = {
    "rebuy_rate": Decimal("0.30"),
    "rating": Decimal("0.25"),
    "ship_48h": Decimal("0.15"),
    "dropship": Decimal("0.15"),
    "cross_border": Decimal("0.15"),
}

CONFIDENCE_BY_SOURCE = {
    "own_table": Decimal("0.98"),
    "erp": Decimal("0.95"),
    "ali1688": Decimal("0.80"),
    "other": Decimal("0.90"),
}
PROTECTED_SOURCES = ("manual", "model")


def _missing(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False


def normalize_external_id(value: object) -> str | None:
    """空串/空白视为无编号；其余去空白后必须是 5–20 位纯数字。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def validate_offer(item: Mapping) -> list[str]:
    """R-01 入池必填：返回逐条原因；空列表表示合法。"""
    reasons: list[str] = []
    external_id = normalize_external_id(item.get("external_id"))
    if external_id is not None and not EXTERNAL_ID_PATTERN.match(external_id):
        reasons.append("外部编号必须是 5–20 位纯数字")
    if _missing(item.get("title")):
        reasons.append("标题不能为空")
    if item.get("source_type") not in SOURCE_TYPES:
        reasons.append("来源类型不合法")
    decision = item.get("decision", "to_compare")
    if decision not in CANDIDATE_DECISIONS:
        reasons.append("候选状态不合法")
    return reasons


def check_batch_size(count: int) -> str | None:
    """R-02 单批上限：超限返回原因，否则 None。"""
    if count > MAX_OFFERS_PER_BATCH:
        return f"单次最多 {MAX_OFFERS_PER_BATCH} 条，本次 {count} 条"
    return None


def dedupe_batch(items: Sequence[Mapping]) -> tuple[list[Mapping], list[Mapping]]:
    """R-03 批内去重：同外部编号保留最后一条，被覆盖的记入冲突。"""
    seen: dict[str, int] = {}
    conflicts: list[Mapping] = []
    kept: list[Mapping] = []
    for item in items:
        external_id = normalize_external_id(item.get("external_id"))
        if external_id is None:
            kept.append(item)
            continue
        if external_id in seen:
            conflicts.append(kept[seen[external_id]])
            kept[seen[external_id]] = item
        else:
            seen[external_id] = len(kept)
            kept.append(item)
    return kept, conflicts


def supplier_score(
    rebuy_rate: Decimal | float | None,
    rating: Decimal | float | None,
    ship_48h: bool | None,
    dropship: bool | None,
    cross_border: bool | None,
) -> Decimal | None:
    """R-05 供应商总分：五项齐全才出分，缺任一项为「待补」。"""
    if rebuy_rate is None or rating is None:
        return None
    if ship_48h is None or dropship is None or cross_border is None:
        return None
    parts = {
        "rebuy_rate": Decimal(str(rebuy_rate)),
        "rating": Decimal(str(rating)) / Decimal("5"),
        "ship_48h": Decimal(1) if ship_48h else Decimal(0),
        "dropship": Decimal(1) if dropship else Decimal(0),
        "cross_border": Decimal(1) if cross_border else Decimal(0),
    }
    total = sum((parts[key] * weight for key, weight in SUPPLIER_WEIGHTS.items()), Decimal(0))
    return (total * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def confidence_for(source_type: str, *, manual_or_locked: bool = False) -> Decimal | None:
    """R-06 置信度：来源定基准；手填与锁定为 1.00；无来源不写。"""
    if manual_or_locked or source_type == "manual":
        return Decimal("1.00")
    return CONFIDENCE_BY_SOURCE.get(source_type)


def is_protected_source(source_type: str | None) -> bool:
    """R-07 保护字段：人工或模型写过的字段，重新导入默认不覆盖。"""
    return source_type in PROTECTED_SOURCES


@dataclass(frozen=True)
class Completeness:
    score: int | None
    covered: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def is_unknown(self) -> bool:
        return self.score is None


def completeness(required_fields: Iterable[str], values: Mapping[str, object]) -> Completeness:
    """R-08 完整度：只数类目必填项；无必填项时不出分（待补）。"""
    required = [key for key in required_fields]
    if not required:
        return Completeness(score=None)
    covered = [key for key in required if not _missing(values.get(key))]
    missing = [key for key in required if key not in covered]
    score = int(Decimal(len(covered)) / Decimal(len(required)) * 100)
    return Completeness(score=score, covered=covered, missing=missing)


def readiness(required_fields: Iterable[str], values: Mapping[str, object]) -> str:
    """R-09 就绪度：差 / 警告 / 正常；无类目模板时未知。"""
    required = list(required_fields)
    if not required:
        return "unknown"
    result = completeness(required, values)
    if _missing(values.get("main_image")):
        return "bad"
    if result.missing:
        return "warning"
    if (result.score or 0) < COMPLETENESS_WARN_BELOW:
        return "warning"
    return "ok"


def attention_needed(status: str, readiness_value: str) -> bool:
    """状态说可上架，但就绪度不达标 → 需要关注。"""
    return status in ("ready", "completed") and readiness_value in ("warning", "bad")


def duplicate_asset(existing_fingerprints: Iterable[str], fingerprint: str) -> bool:
    """R-10 素材判重：同商品同指纹只留一份。"""
    return fingerprint in set(existing_fingerprints)


def variant_limit_exceeded(count: int) -> bool:
    """R-11 变体上限：单商品 ≤20。"""
    return count > MAX_VARIANTS


def evidence_is_complete(record: Mapping) -> bool:
    """R-12 证据可回查：来源、取值路径、采集时间、是否缺失四项齐全。"""
    return (
        not _missing(record.get("source_type"))
        and "value_path" in record
        and record.get("collected_at") is not None
        and "is_missing" in record
    )
