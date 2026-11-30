"""统一使用带时区的 UTC 时间，对应库里的 timestamptz。"""

from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
