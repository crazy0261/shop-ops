"""scheduler 进程入口：30 秒扫描 + 每日 09:00 日报 + 启动回填。"""

from __future__ import annotations

from app.core import scheduler
from app.roles.runtime import database_name, require_settings


ROLE = "scheduler"


def run() -> int:
    settings = require_settings()
    if settings is None:
        return 2
    db_name = database_name(settings)
    if db_name is None:
        return 3
    return scheduler.run(settings.app_db_dsn)


if __name__ == "__main__":
    raise SystemExit(run())
