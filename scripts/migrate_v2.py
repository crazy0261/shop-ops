#!/usr/bin/env python3
"""v2 迁移入口：幂等、可重跑、迁移前自动备份。

用法：
    .venv/bin/python scripts/migrate_v2.py
    .venv/bin/python scripts/migrate_v2.py --db data/workbench.db --no-backup
    .venv/bin/python scripts/migrate_v2.py --check

退出码：
    0 成功（含已是最新版本）
    1 迁移失败或校验不通过
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core import schema_v2  # noqa: E402
from config import settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="通用电商工作台 v2 数据层迁移")
    parser.add_argument("--db", default=str(settings.DB_PATH), help="数据库路径，默认 .env 里的 WORKBENCH_DB_PATH")
    parser.add_argument("--no-backup", action="store_true", help="跳过迁移前备份（仅用于临时测试库）")
    parser.add_argument("--check", action="store_true", help="只检查，不迁移")
    parser.add_argument("--copy-legacy", action="store_true", help="把旧库可 1:1 映射的数据复制到 v2 表（只增不删）")
    args = parser.parse_args()

    db_path = Path(args.db).expanduser().resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        if args.check:
            report = schema_v2.verify(conn)
        else:
            report = schema_v2.apply(conn, db_path, backup=not args.no_backup)
            if args.copy_legacy:
                report["copied"] = schema_v2.copy_legacy_data(conn)
                conn.commit()
            report["verify"] = schema_v2.verify(conn)
    except Exception as exc:  # noqa: BLE001 - CLI 必须给出可读原因
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    finally:
        conn.close()

    print(json.dumps({"ok": True, "db": str(db_path), **report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
