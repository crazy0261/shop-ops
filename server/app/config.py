"""运行配置：从环境变量与 `server/.env` 读取，缺必填项直接失败。"""

from __future__ import annotations

import base64
import os
from pathlib import Path

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = SERVER_ROOT / ".env"


class ConfigError(RuntimeError):
    """配置缺失或非法。消息形如 `config.missing: APP_DB_DSN`。"""


def _env_file() -> Path:
    override = os.environ.get("SHOPOPS_ENV_FILE")
    return Path(override) if override else DEFAULT_ENV_FILE


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_db_dsn: str = Field(min_length=1)
    app_password: str = Field(min_length=1)
    app_master_key: str = Field(min_length=1)
    app_session_ttl_hours: int = Field(default=12, gt=0)

    @field_validator("app_master_key")
    @classmethod
    def _master_key_is_32_bytes(cls, value: str) -> str:
        try:
            # 同时接受标准与 URL-safe 字母表（Fernet.generate_key 生成后者）。
            raw = base64.b64decode(value, altchars=b"-_", validate=True)
        except ValueError as exc:  # pragma: no cover - 消息随 base64 实现变化
            raise ValueError("APP_MASTER_KEY 不是合法 base64") from exc
        if len(raw) != 32:
            raise ValueError("APP_MASTER_KEY 解码后必须恰好 32 字节")
        return value

    @property
    def sqlalchemy_url(self) -> str:
        """SQLAlchemy 2.0 默认会找 psycopg2；项目装的是 psycopg 3。"""
        if self.app_db_dsn.startswith("postgresql://"):
            return "postgresql+psycopg://" + self.app_db_dsn[len("postgresql://") :]
        if self.app_db_dsn.startswith("postgres://"):
            return "postgresql+psycopg://" + self.app_db_dsn[len("postgres://") :]
        return self.app_db_dsn


def _env_name(field: str) -> str:
    return field.upper()


def load_settings() -> Settings:
    """读取配置；缺必填项或取值非法时抛 ConfigError，消息含 `config.missing`/`config.invalid`。"""
    env_file = _env_file()
    try:
        return Settings(_env_file=env_file if env_file.exists() else None)
    except ValidationError as exc:
        problems: list[str] = []
        for error in exc.errors():
            loc = error.get("loc") or ()
            field = str(loc[0]) if loc else "<unknown>"
            name = _env_name(field)
            if error.get("type") == "missing":
                problems.append(f"config.missing: {name}")
            else:
                problems.append(f"config.invalid: {name} ({error.get('msg', '')})")
        raise ConfigError("\n".join(problems)) from exc
