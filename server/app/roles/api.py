"""API 进程入口：监听 127.0.0.1:8000。"""

from __future__ import annotations

import uvicorn

from app.api.app import create_app
from app.roles.runtime import announce, database_name, require_settings

ROLE = "api"
HOST = "127.0.0.1"
PORT = 8000


def run() -> int:
    settings = require_settings()
    if settings is None:
        return 2
    db_name = database_name(settings)
    if db_name is None:
        return 3
    announce(ROLE, db_name)
    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
