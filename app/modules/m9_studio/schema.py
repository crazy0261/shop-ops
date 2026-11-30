"""P4 视频侧表：复用 P0 `core/schema_v2.py` 已建的表，只补列与补缺表。

为什么不再建同名表：P0 已完成 v2 数据层，`video_snapshots` / `video_items` /
`video_cases` / `patterns` / `productions` / `publish_plans` 已经存在。本模块
只做 ALTER TABLE ADD COLUMN（只增不删），以及补充 P0 尚未建的生产链明细表。
"""

from __future__ import annotations

import threading

from config import settings
from core import db

_lock = threading.Lock()
_ready = False

# P0 schema_v2 里的表 + 本模块补的明细表。缺任何一张时先跑 core.db.migrate()。
REQUIRED = (
    "video_snapshots", "video_items", "video_cases", "patterns",
    "productions", "publish_plans", "publish_plan_events", "accounts",
)

# 只加不删。保留 P0 原字段，同时补齐页面/状态机需要的语义列。
ADD_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "video_snapshots": (
        ("snapshot_ref", "TEXT"),
        ("source", "TEXT DEFAULT 'kolsprite_snapshot'"),
        ("adapter", "TEXT DEFAULT 'm5_snapshot'"),
        ("raw_count", "INTEGER NOT NULL DEFAULT 0"),
        ("imported_count", "INTEGER NOT NULL DEFAULT 0"),
        ("kept_count", "INTEGER NOT NULL DEFAULT 0"),
        ("error_code", "TEXT"),
        ("error_message", "TEXT"),
        ("meta_json", "TEXT"),
    ),
    "video_items": (
        ("platform", "TEXT DEFAULT 'tiktok'"),
        ("author_id", "TEXT"),
        ("author_name", "TEXT"),
        ("author_handle", "TEXT"),
        ("fans_cnt", "INTEGER"),
        ("plays", "INTEGER"),
        ("collects", "INTEGER"),
        ("interaction_rate", "REAL"),
        ("pub_time", "TEXT"),
        ("title", "TEXT"),
        ("hashtags", "TEXT"),
        ("product_id", "TEXT"),
        ("product_title", "TEXT"),
        ("product_price", "TEXT"),
        ("product_currency", "TEXT"),
        ("category_name", "TEXT"),
        ("cover_url", "TEXT"),
        ("cover_source", "TEXT DEFAULT 'missing'"),
        ("score", "REAL"),
        ("source", "TEXT DEFAULT 'kolsprite_snapshot'"),
        ("license_note", "TEXT"),
        ("collected_at", "TEXT"),
        ("error_code", "TEXT"),
        ("error_message", "TEXT"),
        ("template_key", "TEXT"),
        ("kept", "INTEGER NOT NULL DEFAULT 1"),
        ("dup_of", "INTEGER"),
        ("dedupe_reason", "TEXT"),
    ),
    "video_cases": (
        ("title", "TEXT"),
        ("product_id", "TEXT"),
        ("score", "REAL"),
    ),
    "patterns": (
        ("credibility", "TEXT DEFAULT 'rule_inferred_public_metadata_no_frame_review'"),
    ),
    "productions": (
        ("production_code", "TEXT"),
        ("batch_id", "TEXT"),
        ("selected_direction_id", "INTEGER"),
        ("title", "TEXT"),
        ("owner", "TEXT"),
        ("next_action", "TEXT"),
    ),
    "publish_plans": (
        ("preflight_json", "TEXT"),
        ("source_production_id", "INTEGER"),
        ("platform_ref", "TEXT"),
    ),
    "accounts": (
        ("content_types", "TEXT"),
        ("notes", "TEXT"),
    ),
    "publish_plan_events": (
        ("actor", "TEXT DEFAULT 'system'"),
    ),
    "publish_jobs": (
        ("remote_status", "TEXT"),
        ("evidence_json", "TEXT"),
    ),
}

NEW_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS production_events (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        production_id INTEGER NOT NULL,
        event_type    TEXT NOT NULL,
        from_stage    TEXT,
        to_stage      TEXT,
        payload_json  TEXT,
        actor         TEXT NOT NULL DEFAULT 'system',
        created_at    TEXT NOT NULL,
        is_test       INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS production_directions (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id   TEXT NOT NULL DEFAULT 'demo',
        production_id  INTEGER NOT NULL,
        direction_key  TEXT NOT NULL,
        title          TEXT NOT NULL,
        concept        TEXT,
        hook           TEXT,
        story_json     TEXT,
        product_value  TEXT,
        casting        TEXT,
        style          TEXT,
        refs_json      TEXT,
        risk_json      TEXT,
        rationale      TEXT,
        score          REAL,
        selected       INTEGER NOT NULL DEFAULT 0,
        created_at     TEXT NOT NULL,
        is_test        INTEGER NOT NULL DEFAULT 1,
        UNIQUE(production_id, direction_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS prompt_versions (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id      TEXT NOT NULL DEFAULT 'demo',
        production_id     INTEGER NOT NULL,
        version_no        INTEGER NOT NULL,
        previous_version_id INTEGER,
        duration_s        REAL,
        ratio             TEXT,
        sound_mode        TEXT,
        prompt_text       TEXT NOT NULL,
        sections_json     TEXT,
        checks_json       TEXT,
        risk_json         TEXT,
        image_pack_json   TEXT,
        change_note       TEXT,
        status            TEXT NOT NULL DEFAULT 'draft',
        created_by        TEXT NOT NULL DEFAULT 'ai',
        created_at        TEXT NOT NULL,
        is_test           INTEGER NOT NULL DEFAULT 1,
        UNIQUE(production_id, version_no)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS prompt_checks (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        production_id INTEGER NOT NULL,
        prompt_id     INTEGER NOT NULL,
        must_fix      INTEGER NOT NULL DEFAULT 0,
        warn          INTEGER NOT NULL DEFAULT 0,
        passed        INTEGER NOT NULL DEFAULT 0,
        issues_json   TEXT,
        confirmed_at  TEXT,
        created_at    TEXT NOT NULL,
        is_test       INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS prompt_check_issues (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id   TEXT NOT NULL DEFAULT 'demo',
        prompt_id      INTEGER NOT NULL,
        check_id       INTEGER,
        severity       TEXT NOT NULL,
        section        TEXT,
        excerpt        TEXT,
        evidence       TEXT,
        recommendation TEXT,
        created_at     TEXT NOT NULL,
        is_test        INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS omni_generations (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id     TEXT NOT NULL DEFAULT 'demo',
        production_id    INTEGER NOT NULL,
        prompt_version_id INTEGER,
        channel          TEXT NOT NULL,
        duration_s       REAL,
        ratio            TEXT,
        budget_points    INTEGER NOT NULL DEFAULT 0,
        image_order_json TEXT,
        project_url      TEXT,
        status           TEXT NOT NULL DEFAULT 'submitted',
        submitted_at     TEXT,
        created_at       TEXT NOT NULL,
        is_test          INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS generated_videos (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id     TEXT NOT NULL DEFAULT 'demo',
        production_id    INTEGER NOT NULL,
        filename         TEXT,
        path             TEXT,
        sha256           TEXT,
        duration_s       REAL,
        width            INTEGER,
        height           INTEGER,
        ratio            TEXT,
        size_bytes       INTEGER,
        watermark_status TEXT,
        first_frame_path TEXT,
        ffprobe_json     TEXT,
        status           TEXT NOT NULL DEFAULT 'valid',
        blocked_reason   TEXT,
        created_at       TEXT NOT NULL,
        is_test          INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS video_diagnoses (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        production_id INTEGER NOT NULL,
        video_id      INTEGER,
        summary       TEXT,
        issues_json   TEXT,
        verdict       TEXT NOT NULL,
        created_at    TEXT NOT NULL,
        is_test       INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS video_user_issues (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        diagnosis_id  INTEGER NOT NULL,
        category      TEXT,
        issue         TEXT,
        decision      TEXT,
        note          TEXT,
        is_test       INTEGER NOT NULL DEFAULT 1
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_prod_directions_prod ON production_directions(production_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_prompt_versions_prod ON prompt_versions(production_id, version_no DESC)",
    "CREATE INDEX IF NOT EXISTS idx_prompt_checks_prod ON prompt_checks(production_id, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_omni_generations_prod ON omni_generations(production_id, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_generated_videos_prod ON generated_videos(production_id, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_video_items_snapshot_v2 ON video_items(workspace_id, snapshot_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_video_items_kept_v3 ON video_items(workspace_id, kept, id)",
    "CREATE INDEX IF NOT EXISTS idx_video_items_category_v3 ON video_items(workspace_id, category_name, id)",
)


def _columns(table: str) -> set[str]:
    return {r["name"] for r in db.query(f"PRAGMA table_info({table})")}


def _has_tables() -> bool:
    names = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    return all(t in names for t in REQUIRED)


def ensure() -> None:
    global _ready
    if _ready:
        return
    with _lock:
        if _ready:
            return
        settings.ensure_dirs()
        # P0 已做 v2 数据层；旧测试库可能只有旧 16 表，先跑 migrate。
        if not _has_tables():
            from core import db as db_module
            db_module.migrate()
        for table, columns in ADD_COLUMNS.items():
            existing = _columns(table)
            if not existing:
                continue
            for name, decl in columns:
                if name not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        # 只回填能由本地文件证明的来源；已有 first_frame 标记不覆盖。
        db.execute(
            "UPDATE video_items SET cover_source='tiktok_cover' "
            "WHERE cover_path IS NOT NULL AND cover_path!='' "
            "AND (cover_source IS NULL OR cover_source='' OR cover_source='missing')"
        )
        db.execute(
            "UPDATE video_items SET cover_source='missing' "
            "WHERE (cover_path IS NULL OR cover_path='') "
            "AND (cover_source IS NULL OR cover_source='' OR cover_source='tiktok_cover' "
            "OR cover_source='first_frame')"
        )
        conn = db.connect()
        try:
            for ddl in NEW_TABLES:
                conn.execute(ddl)
            conn.commit()
        finally:
            pass
        _ready = True


def reset_for_tests() -> None:
    global _ready
    _ready = False
