"""请求依赖：配置与数据库连接。"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
from fastapi import Depends

from app.config import Settings, load_settings
from app.core.session_store import connect


def get_settings() -> Settings:
    return load_settings()


def get_db(settings: Settings = Depends(get_settings)) -> Iterator[psycopg.Connection]:
    conn = connect(settings.app_db_dsn)
    try:
        yield conn
    finally:
        conn.close()
