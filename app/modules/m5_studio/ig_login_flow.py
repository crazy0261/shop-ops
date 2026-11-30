"""页面内小号登录：instaloader 登录一次，把会话存到 data/ig_session。

安全边界：
- 密码只在本次请求的内存里过一遍，用来换会话；不写库、不写文件、不打日志、不回显。
- 不读取浏览器 cookie / 本地存储；登录是独立客户端自己完成的。
- 只保存会话文件（instaloader 自己的序列化格式），下次采集直接复用。
"""

from __future__ import annotations

import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from config import settings
from core.errors import AppError, BadRequest
from modules.m5_studio import ig_collector

PENDING_TTL = 600  # 两步验证这一步最多等 10 分钟
_USER_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")

_lock = threading.Lock()
_pending: dict[str, dict[str, Any]] = {}


class LoginError(AppError):
    code = "E_IG_LOGIN"
    http_status = 400

    def __init__(self, message: str, hint: str = "", **kwargs):
        kwargs.setdefault("extra", {"permanent": True})
        super().__init__(message, hint, **kwargs)


def _clean_username(raw: Any) -> str:
    user = str(raw or "").strip().lstrip("@")
    if not user:
        raise BadRequest("请填小号用户名", "不带 @，比如 yourbrand_backup")
    if not _USER_RE.match(user):
        raise BadRequest("用户名看起来不对", "只填字母、数字、点或下划线；不要带 @、链接或空格")
    return user


def _clean_code(raw: Any) -> str:
    code = str(raw or "").strip().replace(" ", "")
    if not code:
        raise BadRequest("请填两步验证码", "手机 Instagram 里的 6 位码，或 8 位备用码")
    if len(code) > 12:
        raise BadRequest("验证码太长", "输 6 位数字码，或 8 位备用码")
    return code


def _persist_username(username: str) -> None:
    """把 IG_USERNAME 写进 .env，重启后还能用；不动其它键，也不写密码。"""
    env_path: Path = Path(settings.ROOT) / ".env"
    line = f"IG_USERNAME={username}"
    try:
        text = env_path.read_text() if env_path.exists() else ""
        lines = text.splitlines()
        replaced = False
        for i, old in enumerate(lines):
            if old.strip().startswith("IG_USERNAME="):
                lines[i] = line
                replaced = True
                break
        if not replaced:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(line)
        env_path.write_text("\n".join(lines).rstrip() + "\n")
    except Exception:
        # 写 .env 失败不影响本次登录；进程内已经生效，只是重启后要再配一次。
        pass


def _finalize(loader, username: str) -> dict[str, Any]:
    os.environ["IG_USERNAME"] = username
    path = ig_collector.session_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    loader.save_session_to_file(str(path))
    _persist_username(username)
    status = ig_collector.status()
    status["just_logged_in"] = True
    return status


def _prune() -> None:
    now = time.time()
    with _lock:
        for token, entry in list(_pending.items()):
            if now - float(entry.get("ts") or 0) > PENDING_TTL:
                _pending.pop(token, None)


def login(username: Any, password: Any) -> dict[str, Any]:
    user = _clean_username(username)
    pwd = str(password or "")
    if not pwd:
        raise BadRequest("请填密码", "只在本机这次登录用，不会保存")
    if len(pwd) > 200:
        raise BadRequest("密码太长", "检查一下是不是粘多了")

    _prune()
    loader = ig_collector._build_loader()
    try:
        loader.login(user, pwd)
    except Exception as exc:  # noqa: BLE001
        name = type(exc).__name__
        text = str(exc).lower()
        if name == "TwoFactorAuthRequiredException":
            token = secrets.token_urlsafe(12)
            with _lock:
                _pending[token] = {"loader": loader, "username": user, "ts": time.time()}
            return {"need_code": True, "pending_id": token, "username": user}
        if name == "BadCredentialsException":
            raise LoginError("账号或密码不对", "检查用户名和密码；连续失败的话，先去浏览器确认这个号能正常登录",
                             code="E_IG_BAD_CREDENTIALS") from None
        if name == "TooManyRequestsException":
            raise LoginError("Instagram 暂时限制了登录", "等 15–30 分钟再试；别连续点，越点等得越久",
                             code="E_IG_RATE") from None
        if name in {"LoginException", "ConnectionException"} and "checkpoint" in text:
            raise LoginError("Instagram 要你本人确认这次登录",
                             "先在浏览器打开 instagram.com，用同一个小号完成设备确认或人机验证，再回来点一次登录",
                             code="E_IG_CHECKPOINT") from None
        if name in {"LoginException", "ConnectionException"}:
            raise LoginError("Instagram 没让这次登录通过",
                             "先在浏览器确认能登录同一个号，再回来重试；还不行就换个小号",
                             code="E_IG_LOGIN_REJECTED") from None
        raise LoginError("登录没成功", "稍后重试；如果一直不行，看 logs/server.out 里的原始报错",
                         code="E_IG_LOGIN_FAILED") from None

    return _finalize(loader, user)


def submit_code(pending_id: Any, code: Any) -> dict[str, Any]:
    token = str(pending_id or "").strip()
    with _lock:
        entry = _pending.pop(token, None)
    if not entry:
        raise LoginError("验证码这一步过期了", "关掉弹层，重新点一次「登录并保存」", code="E_IG_2FA_EXPIRED")
    if time.time() - float(entry.get("ts") or 0) > PENDING_TTL:
        raise LoginError("验证码这一步过期了", "关掉弹层，重新点一次「登录并保存」", code="E_IG_2FA_EXPIRED")

    value = _clean_code(code)
    loader = entry["loader"]
    username = entry["username"]
    try:
        loader.two_factor_login(value)
    except Exception as exc:  # noqa: BLE001
        name = type(exc).__name__
        if name == "BadCredentialsException":
            with _lock:
                entry["ts"] = time.time()
                _pending[token] = entry
            raise LoginError("验证码不对", "重新看手机上的 6 位码，或用 8 位备用码", code="E_IG_2FA_BAD") from None
        raise LoginError("两步验证没通过", "关掉弹层，重新登录一次再试", code="E_IG_2FA_FAILED") from None

    return _finalize(loader, username)


__all__ = ["login", "submit_code", "LoginError"]
