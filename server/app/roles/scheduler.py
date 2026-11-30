"""scheduler 进程入口：不监听 HTTP；业务扫描留到 B6。"""

from __future__ import annotations

from app.roles.runtime import database_name, require_settings, serve_idle

ROLE = "scheduler"


def run() -> int:
    settings = require_settings()
    if settings is None:
        return 2
    db_name = database_name(settings)
    if db_name is None:
        return 3
    return serve_idle(ROLE, db_name)


if __name__ == "__main__":
    raise SystemExit(run())
