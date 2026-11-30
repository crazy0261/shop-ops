"""G3 自有表（前缀 m5_）：视频语料与采集批次。

不动 core/db.py 的契约表；workspace_id 一律 NOT NULL DEFAULT 'demo'。
"""

from __future__ import annotations

import threading

from config import settings
from core import db

_lock = threading.Lock()
_ready = False

DDL = (
    """
    CREATE TABLE IF NOT EXISTS m5_video_items (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id     TEXT NOT NULL DEFAULT 'demo',
        platform         TEXT NOT NULL DEFAULT 'tiktok',
        keyword          TEXT,
        video_id         TEXT NOT NULL,
        url              TEXT,
        author_id        TEXT,
        author_name      TEXT,
        author_handle    TEXT,
        fans_cnt         INTEGER,
        duration_s       REAL,
        plays            INTEGER,
        likes            INTEGER,
        comments         INTEGER,
        shares           INTEGER,
        collects         INTEGER,
        interaction_rate REAL,
        pub_time         TEXT,
        title            TEXT,
        hashtags         TEXT,
        product_id       TEXT,
        product_title    TEXT,
        product_price    TEXT,
        product_currency TEXT,
        category_name    TEXT,
        cover_url        TEXT,
        cover_path       TEXT,
        phash            TEXT,
        template_key     TEXT,
        score            REAL,
        is_test          INTEGER NOT NULL DEFAULT 1,
        source           TEXT NOT NULL DEFAULT 'kolsprite_snapshot',
        license_note     TEXT,
        raw_json         TEXT,
        fetched_at       TEXT,
        created_at       TEXT NOT NULL,
        dup_of           INTEGER,
        dedupe_reason    TEXT,
        kept             INTEGER NOT NULL DEFAULT 1,
        content_item_id  INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS m5_collect_runs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        keyword      TEXT,
        snapshot     TEXT,
        raw_count    INTEGER NOT NULL DEFAULT 0,
        imported     INTEGER NOT NULL DEFAULT 0,
        skipped      INTEGER NOT NULL DEFAULT 0,
        kept         INTEGER NOT NULL DEFAULT 0,
        dup_count    INTEGER NOT NULL DEFAULT 0,
        capped       INTEGER NOT NULL DEFAULT 0,
        covers_ok    INTEGER NOT NULL DEFAULT 0,
        covers_miss  INTEGER NOT NULL DEFAULT 0,
        meta_json    TEXT,
        created_at   TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_m5_items_ws_kept ON m5_video_items(workspace_id, kept, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_m5_items_video ON m5_video_items(workspace_id, video_id)",
    "CREATE INDEX IF NOT EXISTS idx_m5_runs_ws ON m5_collect_runs(workspace_id, id DESC)",
)


def ensure() -> None:
    global _ready
    if _ready:
        return
    with _lock:
        if _ready:
            return
        settings.ensure_dirs()
        conn = db.connect()
        try:
            for ddl in DDL:
                conn.execute(ddl)
            conn.commit()
        finally:
            pass
        _ready = True


def reset_for_tests() -> None:
    global _ready
    _ready = False
