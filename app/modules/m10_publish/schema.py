"""P5 发布台表：复用 P0 的 accounts / publish_plans / publish_plan_events。"""

from __future__ import annotations

import threading
from datetime import datetime

from config import settings
from core import db

_lock = threading.Lock()
_ready = False

ADD_COLUMNS = {
    "publish_plans": (
        ("preflight_json", "TEXT"),
        ("source_production_id", "INTEGER"),
        ("platform_ref", "TEXT"),
    ),
    "publish_plan_events": (
        ("actor", "TEXT DEFAULT 'system'"),
    ),
    "accounts": (
        ("content_types", "TEXT"),
        ("notes", "TEXT"),
    ),
}


def _columns(table: str) -> set[str]:
    return {r["name"] for r in db.query(f"PRAGMA table_info({table})")}


def ensure() -> None:
    global _ready
    if _ready:
        return
    with _lock:
        if _ready:
            return
        settings.ensure_dirs()
        names = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"accounts", "publish_plans", "publish_plan_events"}.issubset(names):
            db.migrate()
        for table, cols in ADD_COLUMNS.items():
            existing = _columns(table)
            if not existing:
                continue
            for name, decl in cols:
                if name not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        _seed_accounts()
        _ready = True


def _seed_accounts() -> None:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    tiktok = db.query("SELECT * FROM accounts WHERE workspace_id='demo' AND platform='tiktok' ORDER BY id LIMIT 4")
    for row in tiktok:
        db.execute(
            "UPDATE accounts SET label=COALESCE(label, handle), daily_limit=COALESCE(daily_limit, 15), "
            "timezone=COALESCE(timezone, 'America/Los_Angeles'), content_types=COALESCE(content_types, ?), "
            "notes=COALESCE(notes, 'SANDBOX only; no real post'), updated_at=? WHERE id=?",
            ('["video","photo"]', now, row["id"]),
        )
    for i in range(1, 5):
        handle = f"demo_ig_0{i}"
        row = db.query_one(
            "SELECT id FROM accounts WHERE workspace_id='demo' AND platform='instagram' AND handle=?", (handle,)
        )
        if row:
            db.execute(
                "UPDATE accounts SET label=COALESCE(label, ?), daily_limit=8, timezone='America/Los_Angeles', "
                "content_types=?, notes='SANDBOX only; IG product tag unavailable', updated_at=? WHERE id=?",
                (f"Demo IG 0{i}", '["photo","reel"]', now, row["id"]),
            )
        else:
            db.execute(
                "INSERT INTO accounts (workspace_id, platform, handle, label, env_profile, daily_limit, timezone, status, "
                "content_types, notes, is_test, updated_at) VALUES ('demo','instagram',?,?,?,8,'America/Los_Angeles','active',?,?,1,?)",
                (handle, f"Demo IG 0{i}", f"env-ig-0{i}", '["photo","reel"]',
                 "SANDBOX only; IG product tag unavailable", now),
            )


def reset_for_tests() -> None:
    global _ready
    _ready = False
