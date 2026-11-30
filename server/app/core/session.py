"""会话的纯逻辑：口令比较、令牌生成与摘要。不依赖 Web 框架或 ORM。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime

TOKEN_BYTES = 32
COOKIE_NAME = "shopops_session"


def password_matches(expected: str, submitted: str) -> bool:
    """常量时间比较，避免按响应时间猜口令（R-01）。"""
    return hmac.compare_digest(expected.encode("utf-8"), submitted.encode("utf-8"))


def generate_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_digest(token: str) -> str:
    """库里只存摘要，令牌本身不落库。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_expired(expires_at: datetime, now: datetime) -> bool:
    return expires_at <= now
