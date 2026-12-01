"""B6 店铺与配置规则内核（R-01~R-14，纯函数）。"""

from __future__ import annotations

from urllib.parse import urlparse

STORE_STATUSES = ("enabled", "disabled")
AUTH_STATUSES = ("authorized", "expired", "not_authorized")
AUTH_LABELS = {"authorized": "已授权", "expired": "已过期", "not_authorized": "未授权"}
PLUGIN_KINDS = ("ali1688", "daren", "designkit")
PLUGIN_LABELS = {"ali1688": "1688 开放平台", "daren": "达人精灵", "designkit": "DesignKit"}
PLUGIN_FIELDS = {
    "ali1688": ("app_key", "app_secret", "auth_url", "api_base"),
    "daren": ("account", "snapshot_dir"),
    "designkit": ("access_token", "cli_path"),
}
SECRET_FIELDS = {
    "ali1688": {"app_secret"},
    "daren": set(),
    "designkit": {"access_token"},
}
ALIAS_MAX = 12


class SettingsError(ValueError):
    pass


def validate_store(
    *,
    name: str,
    alias: str,
    country: str,
    authorization_url: str | None,
) -> None:
    if not (name or "").strip():
        raise SettingsError("店铺名称必填")
    alias_text = (alias or "").strip()
    if not alias_text:
        raise SettingsError("别名必填")
    if len(alias_text) > ALIAS_MAX:
        raise SettingsError(f"别名最多 {ALIAS_MAX} 个字")
    if not (country or "").strip():
        raise SettingsError("国家必填：一店一国")
    if authorization_url:
        if not valid_url(authorization_url):
            raise SettingsError("授权地址必须是合法的 http/https 链接")


def valid_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def validate_handle(handle: str) -> None:
    text = (handle or "").strip()
    if not text.startswith("@") or len(text) <= 1:
        raise SettingsError("平台号必须以 @ 开头")


def validate_account_status(status: str) -> None:
    if status not in AUTH_STATUSES:
        raise SettingsError("授权状态只能是 已授权 / 已过期 / 未授权")


def validate_plugin_fields(kind: str, fields: dict) -> None:
    if kind not in PLUGIN_KINDS:
        raise SettingsError("插件只能是 1688 / 达人精灵 / DesignKit")
    allowed = set(PLUGIN_FIELDS[kind])
    unknown = set(fields) - allowed
    if unknown:
        raise SettingsError("字段不在白名单内：" + "、".join(sorted(unknown)))


def delete_blockers(
    *,
    has_listing: bool,
    has_plans: bool,
    has_finance: bool,
    has_metrics: bool,
) -> list[str]:
    """R-07：四类业务数据任一存在即禁删；页面只渲染结果。"""
    reasons: list[str] = []
    if has_listing:
        reasons.append("已有 Listing")
    if has_plans:
        reasons.append("已有发布计划")
    if has_finance:
        reasons.append("已有资金记录")
    if has_metrics:
        reasons.append("已有指标或日报")
    return reasons


def deletion_denied(*, is_test: bool, blockers: list[str]) -> str | None:
    if is_test:
        return "测试店不可删除，只能停用"
    if blockers:
        return "这家店已经有业务数据（" + "、".join(blockers) + "），只能停用，不能删除"
    return None


def mask_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    if not parsed.netloc:
        return "****"
    return f"{parsed.netloc}/…"
