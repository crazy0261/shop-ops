"""G3 自有表（契约允许模块加表，必须带前缀）：m4_image_plans / m4_image_qa。

只建自己的表，不动 core/db.py 的 16 张契约表；workspace_id 全部 NOT NULL DEFAULT 'demo'。
"""

from __future__ import annotations

import threading

from config import settings
from core import db

_lock = threading.Lock()
_ready = False

DDL = (
    """
    CREATE TABLE IF NOT EXISTS m4_image_plans (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        product_id    INTEGER NOT NULL,
        platform      TEXT NOT NULL,
        template_key  TEXT NOT NULL,
        seq           INTEGER NOT NULL,
        prompt        TEXT,
        width         INTEGER,
        height        INTEGER,
        filename      TEXT,
        required_json TEXT,
        gaps_json     TEXT,
        guard_json    TEXT,
        status        TEXT NOT NULL DEFAULT 'planned',
        asset_id      INTEGER,
        created_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS m4_image_qa (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id     TEXT NOT NULL DEFAULT 'demo',
        asset_id         INTEGER NOT NULL,
        composition      INTEGER NOT NULL DEFAULT 0,
        ratio_ok         INTEGER NOT NULL DEFAULT 0,
        material_texture INTEGER NOT NULL DEFAULT 0,
        text_correct     INTEGER NOT NULL DEFAULT 0,
        no_extras        INTEGER NOT NULL DEFAULT 0,
        no_watermark     INTEGER NOT NULL DEFAULT 0,
        passed           INTEGER NOT NULL DEFAULT 0,
        reviewer         TEXT,
        note             TEXT,
        created_at       TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_m4_plans_ws_product ON m4_image_plans(workspace_id, product_id)",
    "CREATE INDEX IF NOT EXISTS idx_m4_qa_asset ON m4_image_qa(asset_id, id DESC)",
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
    """测试切库后备：下次 ensure 重新建表。"""
    global _ready
    _ready = False
