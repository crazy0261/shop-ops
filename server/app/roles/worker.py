"""worker 进程入口：不监听 HTTP；按行级租约领取任务。"""

from __future__ import annotations

from app.roles.runtime import database_name, require_settings, serve_queue

ROLE = "worker"


def run() -> int:
    settings = require_settings()
    if settings is None:
        return 2
    db_name = database_name(settings)
    if db_name is None:
        return 3
    return serve_queue(ROLE, db_name, settings.app_db_dsn)


if __name__ == "__main__":
    raise SystemExit(run())
