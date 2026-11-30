"""W8 去重阈值：写死在配置里，不接受口头判断（2D 派活包“禁止”第 3 条）。

要调阈值：改这个文件 + 在回执里申请；不许在 UI 里临时改一个数就当判重。
"""

from __future__ import annotations

PHASH_MAX_HAMMING = 8      # 64 bit pHash 汉明距离 ≤ 8 视为“画面近同”
DURATION_TOLERANCE_S = 2.0 # 时长差 ≤ 2s 才算同一条
MAX_PER_AUTHOR_TEMPLATE = 3  # 同一作者同一模板只留最优 3 条
COVER_MIN_BYTES = 2048     # 小于 2KB 的封面按“抓取失败”处理
COVER_TIMEOUT_S = 12.0
COVER_WORKERS = 6

THRESHOLD_DOC = {
    "phash_max_hamming": PHASH_MAX_HAMMING,
    "duration_tolerance_s": DURATION_TOLERANCE_S,
    "max_per_author_template": MAX_PER_AUTHOR_TEMPLATE,
    "cover_min_bytes": COVER_MIN_BYTES,
    "rule": "三重判重：pHash 汉明 ≤ 阈值 + 时长差 ≤ 容差 + 同一作者，三条同时成立才判重；缺 pHash 时显式记为降级，不判重也不当已去重",
}
