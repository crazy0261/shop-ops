"""1688 开放平台凭证的本地配置。

边界：
- 凭证只写本机 `.env`，不进数据库、不进页面、不写日志、不回显明文。
- 写盘后同步更新进程内 settings 与 openapi1688.client，免重启即可测试。
- 页面只返回掩码状态；AppSecret / AccessToken 永远不回传。
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

from config import settings
from core.errors import AppError

FIELD_TO_ENV = {
    "app_key": "ALI1688_APP_KEY",
    "app_secret": "ALI1688_APP_SECRET",
    "access_token": "ALI1688_ACCESS_TOKEN",
    "refresh_token": "ALI1688_REFRESH_TOKEN",
    "search_api": "ALI1688_SEARCH_API",
    "detail_api": "ALI1688_DETAIL_API",
}

# 只允许配置字符，禁止换行、引号、# 注释符和 shell 元字符。
_SAFE = re.compile(r"^[A-Za-z0-9._~+/=:${}-]+$")
_KEY = re.compile(r"^[A-Za-z0-9]{4,40}$")
_PATH = re.compile(r"^[A-Za-z0-9._/-]{4,200}$")

_TOKEN_FIELDS = {"app_secret", "access_token", "refresh_token"}


def _clean(field: str, raw: Any) -> str:
    value = str(raw or "").strip()
    if not value:
        return ""
    if len(value) > 1024 or "\n" in value or "\r" in value:
        raise BadConfig(f"{field} 含非法字符")
    if not _SAFE.match(value):
        raise BadConfig(f"{field} 含非法字符")
    if field == "app_key" and not _KEY.match(value):
        raise BadConfig("app_key 只允许 4–40 位字母数字")
    if field in {"search_api", "detail_api"}:
        if not _PATH.match(value):
            raise BadConfig(f"{field} 只能是字母、数字、点、斜杠、下划线、横线")
        value = value.lstrip("/")
    return value


class BadConfig(AppError):
    code = "E_ALI1688_CONFIG"
    http_status = 400

    def __init__(self, message: str, hint: str = "至少填 AppKey / AppSecret / AccessToken；只填新值才会写 .env，已有值会保留") -> None:
        super().__init__(message, hint)


def _read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _write_env(path: Path, updates: dict[str, str]) -> None:
    """原子替换 .env，只改目标键，保留其他配置与注释。"""
    if path.is_symlink():
        raise BadConfig(".env 不能是符号链接")
    lines: list[str] = []
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
    remaining = dict(updates)
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                out.append(f"{key}={remaining.pop(key)}")
                continue
        out.append(line)
    if remaining:
        if out and out[-1].strip():
            out.append("")
        out.append("# 1688 开放平台（由货源接入页写入，权限 600）")
        for key, value in remaining.items():
            out.append(f"{key}={value}")
    content = "\n".join(out).rstrip() + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_credentials(updates: dict[str, Any], *, root: Path | str | None = None) -> dict:
    """保存页面提交的凭证；空值表示保留原值。返回可公开的掩码状态。"""
    root_path = Path(root or settings.ROOT)
    cleaned: dict[str, str] = {}
    for field, env_name in FIELD_TO_ENV.items():
        if field not in updates:
            continue
        value = _clean(field, updates.get(field))
        if value:
            cleaned[env_name] = value

    if not cleaned:
        raise BadConfig("没有填写任何新凭证")

    env_path = root_path / ".env"
    merged = _read_env(env_path)
    merged.update(cleaned)
    _write_env(env_path, cleaned)

    # 只有写真实项目根时才更新进程内单例；测试用临时目录不污染运行时。
    if root_path.resolve() == Path(settings.ROOT).resolve():
        _apply_runtime(merged)
    return public_status(merged)


def _apply_runtime(env: dict[str, str]) -> None:
    from modules.m1_sourcing.openapi1688 import client

    settings.ALI1688_APP_KEY = env.get("ALI1688_APP_KEY", settings.ALI1688_APP_KEY)
    settings.ALI1688_APP_SECRET = env.get("ALI1688_APP_SECRET", settings.ALI1688_APP_SECRET)
    settings.ALI1688_ACCESS_TOKEN = env.get("ALI1688_ACCESS_TOKEN", settings.ALI1688_ACCESS_TOKEN)
    settings.ALI1688_REFRESH_TOKEN = env.get("ALI1688_REFRESH_TOKEN", settings.ALI1688_REFRESH_TOKEN)
    settings.ALI1688_SEARCH_API = env.get("ALI1688_SEARCH_API", settings.ALI1688_SEARCH_API)
    settings.ALI1688_DETAIL_API = env.get("ALI1688_DETAIL_API", settings.ALI1688_DETAIL_API)
    client.app_key = settings.ALI1688_APP_KEY
    client.app_secret = settings.ALI1688_APP_SECRET
    client.access_token = settings.ALI1688_ACCESS_TOKEN
    client.search_api = settings.ALI1688_SEARCH_API
    client.detail_api = settings.ALI1688_DETAIL_API
    client.base = settings.ALI1688_API_BASE.rstrip("/")
    client.timeout = settings.ALI1688_TIMEOUT


def _mask(value: str, keep: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= keep * 2:
        return value[:2] + "****"
    return f"{value[:keep]}****{value[-keep:]}"


def public_status(env: dict[str, str] | None = None) -> dict:
    env = env or _read_env(Path(settings.ROOT) / ".env")
    app_key = env.get("ALI1688_APP_KEY", "")
    configured = bool(app_key and env.get("ALI1688_APP_SECRET") and env.get("ALI1688_ACCESS_TOKEN"))
    return {
        "configured": configured,
        "app_key": _mask(app_key),
        "app_secret_present": bool(env.get("ALI1688_APP_SECRET")),
        "access_token_present": bool(env.get("ALI1688_ACCESS_TOKEN")),
        "refresh_token_present": bool(env.get("ALI1688_REFRESH_TOKEN")),
        "search_api": env.get("ALI1688_SEARCH_API") or settings.ALI1688_SEARCH_API,
        "detail_api": env.get("ALI1688_DETAIL_API") or settings.ALI1688_DETAIL_API,
        "env_path": str(Path(settings.ROOT) / ".env"),
    }


def refresh_access_token() -> dict:
    """用 refresh_token 换新的 access_token；官方 getToken 不签名。"""
    if not (settings.ALI1688_APP_KEY and settings.ALI1688_APP_SECRET and settings.ALI1688_REFRESH_TOKEN):
        raise BadConfig(
            "缺少 AppKey / AppSecret / RefreshToken，无法刷新",
            "先填这三项再点刷新；或直接粘贴新的 AccessToken",
            code="E_ALI1688_REFRESH",
        )
    import requests

    url = f"{settings.ALI1688_API_BASE.rstrip('/')}/http/1/system.oauth2/getToken/{settings.ALI1688_APP_KEY}"
    try:
        resp = requests.post(
            url,
            data={
                "grant_type": "refresh_token",
                "need_refresh_token": "true",
                "client_id": settings.ALI1688_APP_KEY,
                "client_secret": settings.ALI1688_APP_SECRET,
                "refresh_token": settings.ALI1688_REFRESH_TOKEN,
            },
            timeout=settings.ALI1688_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            f"刷新 token 时连不上 1688：{type(exc).__name__}",
            "检查网络/代理后重试；不要连续刷新",
            code="E_ALI1688_NETWORK",
        ) from exc
    if resp.status_code != 200:
        raise AppError(
            f"刷新 token 返回 HTTP {resp.status_code}",
            "检查 AppKey/AppSecret 与 refresh_token 是否过期",
            code="E_ALI1688_REFRESH",
        )
    try:
        body = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            "刷新 token 返回的不是 JSON",
            "多半是 AppKey/Secret 不匹配；到 1688 开放平台核对",
            code="E_ALI1688_REFRESH",
        ) from exc
    payload = body.get("result") if isinstance(body.get("result"), dict) else body
    access_token = str(payload.get("access_token") or "").strip()
    if not access_token:
        detail = payload.get("error_description") or payload.get("error") or body.get("error_message") or "未返回 access_token"
        raise AppError(
            f"刷新 token 失败：{detail}",
            "检查 refresh_token 是否过期；过期后需重新授权",
            code="E_ALI1688_REFRESH",
        )
    new_refresh = str(payload.get("refresh_token") or "").strip()
    updates = {"access_token": access_token}
    if new_refresh:
        updates["refresh_token"] = new_refresh
    status = save_credentials(updates)
    return {
        **status,
        "expires_in": payload.get("expires_in"),
        "refresh_token_expires_in": payload.get("refresh_token_expires_in"),
    }
