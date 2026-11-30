"""数据基线自检：`python -m app.db_tables` 列出 B0 的七张表。"""

from __future__ import annotations

import sys

import psycopg

from app.config import ConfigError, load_settings

QUERY = """
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND (table_name = 'cfg_stores' OR table_name LIKE 'core\\_%' ESCAPE '\\')
ORDER BY table_name
"""


def main() -> int:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2

    with psycopg.connect(settings.app_db_dsn) as conn:
        names = [row[0] for row in conn.execute(QUERY).fetchall()]

    for name in names:
        print(name)

    core = [name for name in names if name.startswith("core_")]
    if len(names) != 7 or len(core) != 6 or "cfg_stores" not in names:
        print(
            f"db-tables: 期望 6 张 core_ + 1 张 cfg_stores，实际 {len(core)} + "
            f"{1 if 'cfg_stores' in names else 0}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
