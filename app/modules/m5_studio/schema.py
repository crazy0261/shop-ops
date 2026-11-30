"""P3 参考库 + 图片工作台的增量表/列。

P0 已用 `core/schema_v2.py` 建好 reference_* / image_batches / image_sets 等表；
这里只做两类事：
1) 给 P0 表补 P3 需要的只增不删列；
2) 补 P0 尚未定义的风格线程、六项 QA、提示词版本三张明细表。
不重建任何 P0 表，不覆盖已有数据。
"""

from __future__ import annotations

import threading
from pathlib import Path

from config import settings
from core import db

_lock = threading.Lock()
_ready_paths: set[str] = set()

REQUIRED_TABLES = (
    "reference_collections", "reference_items", "reference_snapshots",
    "image_batches", "image_generations", "image_edits", "image_publications",
    "image_sets", "image_set_assets", "media_assets", "asset_lineage",
    "products", "product_fields", "accounts",
)

ADD_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "reference_collections": (
        ("keyword", "TEXT"),
        ("source", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "reference_items": (
        ("media_asset_id", "INTEGER"),
        ("duplicate_of_item_id", "INTEGER"),
        ("duplicate_distance", "INTEGER"),
        ("source_meta_json", "TEXT"),
    ),
    "image_batches": (
        ("thread_id", "INTEGER"),
        ("mock", "INTEGER NOT NULL DEFAULT 0"),
        ("structure_only", "INTEGER NOT NULL DEFAULT 0"),
        ("style_json", "TEXT"),
        ("prompt_version_id", "INTEGER"),
        ("failed", "INTEGER NOT NULL DEFAULT 0"),
        ("base_keys_json", "TEXT"),
        ("qa_summary_json", "TEXT"),
    ),
    "image_generations": (
        ("base_item_id", "INTEGER"),
        ("prompt_zh", "TEXT"),
        ("qa_json", "TEXT"),
        ("updated_at", "TEXT"),
    ),
    "image_edits": (
        ("model", "TEXT"),
        ("prompt_zh", "TEXT"),
        ("trace_json", "TEXT"),
        ("error", "TEXT"),
        ("updated_at", "TEXT"),
    ),
    "image_publications": (
        ("status", "TEXT NOT NULL DEFAULT 'verification_needed'"),
        ("note", "TEXT"),
        ("created_at", "TEXT"),
    ),
    "image_sets": (
        ("ai_disclosure_json", "TEXT"),
        ("name", "TEXT"),
    ),
    "media_assets": (
        ("rights_status", "TEXT NOT NULL DEFAULT 'unknown'"),
        ("source_item_id", "INTEGER"),
        ("generation_id", "INTEGER"),
        ("edit_id", "INTEGER"),
    ),
}

NEW_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS image_style_threads (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id        TEXT NOT NULL DEFAULT 'demo',
        product_id          INTEGER NOT NULL,
        account_handle      TEXT NOT NULL,
        backend             TEXT NOT NULL DEFAULT 'workbench',
        conversation_id     TEXT NOT NULL,
        conversation_url    TEXT,
        conversation_ref    TEXT,
        style_json          TEXT,
        style_version       INTEGER NOT NULL DEFAULT 1,
        product_updated_at  TEXT,
        status              TEXT NOT NULL DEFAULT 'active',
        is_test             INTEGER NOT NULL DEFAULT 1,
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL,
        UNIQUE(workspace_id, product_id, account_handle, backend)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_qa (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id    TEXT NOT NULL DEFAULT 'demo',
        asset_id        INTEGER NOT NULL,
        subject_ok      INTEGER NOT NULL DEFAULT 0,
        ratio_ok        INTEGER NOT NULL DEFAULT 0,
        text_ok         INTEGER NOT NULL DEFAULT 0,
        material_ok     INTEGER NOT NULL DEFAULT 0,
        compliance_ok   INTEGER NOT NULL DEFAULT 0,
        product_match   INTEGER NOT NULL DEFAULT 0,
        passed          INTEGER NOT NULL DEFAULT 0,
        reviewer        TEXT,
        note            TEXT,
        checks_json     TEXT,
        is_test         INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_prompt_versions (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        product_id    INTEGER NOT NULL,
        batch_id      INTEGER,
        version_no    INTEGER NOT NULL DEFAULT 1,
        prompt        TEXT NOT NULL,
        prompt_zh     TEXT,
        guard_json    TEXT,
        style_json    TEXT,
        is_test       INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL,
        UNIQUE(workspace_id, product_id, version_no)
    )
    """,
)

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_reference_items_dupe ON reference_items(workspace_id, duplicate_of_item_id)",
    "CREATE INDEX IF NOT EXISTS idx_reference_items_rights ON reference_items(workspace_id, rights_status, status)",
    "CREATE INDEX IF NOT EXISTS idx_reference_items_aspect ON reference_items(workspace_id, aspect_ratio)",
    "CREATE INDEX IF NOT EXISTS idx_reference_items_heat ON reference_items(workspace_id, heat_score)",
    "CREATE INDEX IF NOT EXISTS idx_reference_snapshots_item ON reference_snapshots(workspace_id, item_id, captured_at)",
    "CREATE INDEX IF NOT EXISTS idx_image_threads_product ON image_style_threads(workspace_id, product_id, account_handle)",
    "CREATE INDEX IF NOT EXISTS idx_image_qa_asset ON image_qa(workspace_id, asset_id, passed)",
    "CREATE INDEX IF NOT EXISTS idx_image_prompts_product ON image_prompt_versions(workspace_id, product_id, version_no)",
    "CREATE INDEX IF NOT EXISTS idx_image_batches_thread ON image_batches(workspace_id, thread_id, status)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_image_gen_base_asset ON image_generations(workspace_id, base_asset_id) WHERE base_asset_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_image_gen_base_item ON image_generations(workspace_id, base_item_id) WHERE base_item_id IS NOT NULL",
)


def _columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def ensure() -> None:
    key = str(Path(settings.DB_PATH).resolve())
    if key in _ready_paths:
        return
    with _lock:
        if key in _ready_paths:
            return
        settings.ensure_dirs()
        # 空库或 P0 迁移未跑时，先让底座把 v2 表建齐。
        names = {
            row["name"] for row in db.query(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if not set(REQUIRED_TABLES).issubset(names):
            db.migrate()
            names = {
                row["name"] for row in db.query(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        if not set(REQUIRED_TABLES).issubset(names):
            missing = sorted(set(REQUIRED_TABLES) - names)
            raise RuntimeError(f"P3 依赖表缺失：{missing}；先跑 scripts/migrate_v2.py")

        conn = db.connect()
        try:
            for table, columns in ADD_COLUMNS.items():
                have = _columns(conn, table)
                for name, decl in columns:
                    if name not in have:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            for ddl in NEW_TABLES:
                conn.execute(ddl)
            for idx in INDEXES:
                conn.execute(idx)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        _ready_paths.add(key)


def reset_cache() -> None:
    """测试切库后清缓存；生产不调用。"""
    _ready_paths.clear()
