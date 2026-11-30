"""B6 信封加密端口：主密钥加密数据密钥，数据密钥加密凭据。

主密钥从环境变量或项目配置文件读取；密文入库，掩码由后端生成。
"""

from __future__ import annotations

import base64
import json
import os

from cryptography.fernet import Fernet, InvalidToken

MASTER_KEY_ENV = "APP_MASTER_KEY"


class CryptoUnavailable(RuntimeError):
    """主密钥缺失或不合法；服务应拒绝启动。"""


def _raw_master_key() -> str | None:
    raw = os.environ.get(MASTER_KEY_ENV)
    if raw:
        return raw
    try:
        from app.config import load_settings

        return load_settings().app_master_key
    except Exception:  # pragma: no cover - 配置缺失时由调用方转成 CryptoUnavailable
        return None


def _master_key() -> bytes:
    raw = _raw_master_key()
    if not raw:
        raise CryptoUnavailable(f"缺少主密钥环境变量 {MASTER_KEY_ENV}")
    try:
        key = base64.b64decode(raw, altchars=b"-_", validate=True)
    except (ValueError, TypeError) as exc:
        raise CryptoUnavailable("主密钥不是合法的 base64") from exc
    if len(key) != 32:
        raise CryptoUnavailable("主密钥长度必须是 32 字节")
    return key


def _master_fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_master_key()))


def require_ready() -> None:
    """启动自检：主密钥缺失时拒绝启动。"""
    _master_key()


def encrypt(plaintext: str) -> tuple[str, str]:
    """返回（信封密文, 掩码）。信封：主密钥加密数据密钥，数据密钥加密凭据。"""
    master = _master_fernet()
    data_key = Fernet.generate_key()
    wrapped_key = master.encrypt(data_key).decode("utf-8")
    cipher = Fernet(data_key).encrypt(plaintext.encode("utf-8")).decode("utf-8")
    envelope = json.dumps(
        {"v": 1, "wrapped_key": wrapped_key, "cipher": cipher},
        separators=(",", ":"),
    )
    return envelope, mask(plaintext)


def decrypt(cipher_text: str) -> str:
    master = _master_fernet()
    try:
        envelope = json.loads(cipher_text)
        data_key = master.decrypt(envelope["wrapped_key"].encode("utf-8"))
        return (
            Fernet(data_key).decrypt(envelope["cipher"].encode("utf-8")).decode("utf-8")
        )
    except (KeyError, ValueError, InvalidToken) as exc:
        raise CryptoUnavailable("密文无法解密（主密钥不匹配或密文损坏）") from exc


def mask(plaintext: str) -> str:
    """后端生成的掩码：短值全遮，长值只留首尾各少量字符。"""
    if len(plaintext) <= 12:
        return "****"
    if len(plaintext) <= 16:
        return f"{plaintext[:2]}****{plaintext[-2:]}"
    return f"{plaintext[:4]}{'*' * 8}{plaintext[-4:]}"
