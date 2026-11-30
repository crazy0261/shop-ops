"""配置自检入口：`python -m app.config_check`。"""

from __future__ import annotations

import sys

import psycopg

from app.config import ConfigError, load_settings


def main() -> int:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2

    print(settings.app_session_ttl_hours)

    try:
        with psycopg.connect(settings.app_db_dsn) as conn:
            print(conn.execute("select 1").fetchone()[0])
    except psycopg.Error as exc:
        print(f"config.db_unreachable: {exc}".strip(), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
