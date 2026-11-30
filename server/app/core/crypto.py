"""B6 信封加密端口：主密钥环境注入，密文入库，掩码由后端生成。"""

from __future__ import annotations

import base64
import os

from cryptography.fernet import Fernet, InvalidToken

MASTER_KEY_ENV = "APP_MASTER_KEY"


class CryptoUnavailable(RuntimeError):
    """主密钥缺失或不合法；服务应拒绝启动。"""


def _master_key() -> bytes:
    raw = os.environ.get(MASTER_KEY_ENV)
    if not raw:
        raise CryptoUnavailable(f"缺少主密钥环境变量 {MASTER_KEY_ENV}")
    try:
        key = base64.urlsafe_b64decode(raw.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise CryptoUnavailable("主密钥不是合法的 base64") from exc
    if len(key) != 32:
        raise CryptoUnavailable("主密钥长度必须是 32 字节")
    return key


def require_ready() -> None:
    """启动自检：主密钥缺失时拒绝启动。"""
    _master_key()


def encrypt(plaintext: str) -> tuple[str, str]:
    """返回（密文, 掩码）；掩码只保留首尾少量字符。"""
    token = Fernet(base64.urlsafe_b64encode(_master_key())).encrypt(
        plaintext.encode("utf-8")
    )
    return token.decode("utf-8"), mask(plaintext)


def decrypt(cipher_text: str) -> str:
    try:
        return (
            Fernet(base64.urlsafe_b64encode(_master_key()))
            .decrypt(cipher_text.encode("utf-8"))
            .decode("utf-8")
        )
    except InvalidToken as exc:
        raise CryptoUnavailable("密文无法解密（主密钥不匹配或密文损坏）") from exc


def mask(plaintext: str) -> str:
    """后端生成的掩码：短值全遮，长值保留前 4 后 4。"""
    if len(plaintext) <= 8:
        return "****"
    return f"{plaintext[:4]}{'*' * 8}{plaintext[-4:]}"
