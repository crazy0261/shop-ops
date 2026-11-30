"""P4 TikTok 采集台去重：pHash + 时长 + 作者三重判重；同作者同模板只留最优 3 条。

阈值与 W8 保持同一套（`modules.m5_video.thresholds`），避免两套口径漂移。
纯函数，不写库、不联网。
"""

from __future__ import annotations

import re
from typing import Any

from modules.m4_image.phash import hamming
from modules.m5_video import thresholds


def classify_template(title: str, seconds: float | None, has_product: bool) -> str:
    """按标题/时长/是否带货给条目打粗模板标签；只用于配额，不冒充内容结论。"""
    low = (title or "").lower()
    if re.search(r"\?|tired of|struggl|hate (my|this)|problem|need (a|this)|finally", low):
        return "problem_solution"
    if re.search(r"unbox|asmr|satisfying|oddly", low):
        return "sensory_unbox"
    if re.search(r"\bvs\.?\b|versus|dupe|alternative|compare", low):
        return "spec_compare"
    if seconds is not None and seconds <= 15:
        return "fast_demo"
    if len(re.findall(r"#\w+", title or "")) >= 3:
        return "hashtag_demo"
    if has_product:
        return "product_demo"
    return "story_demo"


def score_item(plays: int | None, likes: int | None, shares: int | None) -> float:
    return round(float(plays or 0) / 1000.0 + float(likes or 0) / 200.0 + float(shares or 0) / 1000.0, 3)


def dedupe_rows(items: list[dict[str, Any]], phash_max: int | None = None,
                duration_tol: float | None = None, max_per: int | None = None) -> dict[str, Any]:
    """
    items 需含 id / author_id / duration_s / phash / template_key / score。
    返回 {"decisions": {id: {kept, dup_of, reason}, ...}, "kept": n, "dup": n, "capped": n, "degraded": n}
    """
    phash_max = thresholds.PHASH_MAX_HAMMING if phash_max is None else phash_max
    duration_tol = thresholds.DURATION_TOLERANCE_S if duration_tol is None else duration_tol
    max_per = thresholds.MAX_PER_AUTHOR_TEMPLATE if max_per is None else max_per

    decisions: dict[int, dict] = {}
    kept_items: list[dict] = []
    per_author_template: dict[tuple[str, str], int] = {}
    degraded = 0

    ordered = sorted(items, key=lambda it: (-float(it.get("score") or 0), int(it.get("id") or 0)))
    for item in ordered:
        row_id = int(item.get("id"))
        author = str(item.get("author_id") or "")
        phash = item.get("phash") or ""
        duration = float(item.get("duration_s") or 0)
        template = item.get("template_key") or "unknown"

        if not phash:
            degraded += 1

        dup_of = None
        for prior in kept_items:
            if str(prior.get("author_id") or "") != author or not author:
                continue
            if not phash or not prior.get("phash"):
                continue
            if hamming(phash, prior["phash"]) > phash_max:
                continue
            if abs(duration - float(prior.get("duration_s") or 0)) > duration_tol:
                continue
            dup_of = prior
            break

        if dup_of is not None:
            decisions[row_id] = {"kept": False, "dup_of": int(dup_of.get("id")), "reason": "三重判重（pHash+时长+作者）"}
            continue

        key = (author, template)
        count = per_author_template.get(key, 0)
        if count >= max_per:
            decisions[row_id] = {"kept": False, "dup_of": None,
                                 "reason": f"同一作者同一模板只留最优 {max_per} 条"}
            continue

        per_author_template[key] = count + 1
        kept_items.append(item)
        decisions[row_id] = {"kept": True, "dup_of": None, "reason": ""}

    return {
        "decisions": decisions,
        "kept": len(kept_items),
        "dup": sum(1 for d in decisions.values() if d["dup_of"]),
        "capped": sum(1 for d in decisions.values() if not d["kept"] and not d["dup_of"]),
        "degraded": degraded,
        "thresholds": {
            "phash_max_hamming": phash_max,
            "duration_tolerance_s": duration_tol,
            "max_per_author_template": max_per,
        },
    }
