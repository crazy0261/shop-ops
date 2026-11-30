"""SQLite（WAL）访问层：建表、连接、事务、查询。

契约第三节的 16 张表字段写死，这里一次性建齐。
- 金额一律 TEXT 存 DECIMAL 字符串（不用 float）
- 时间一律 ISO8601 带时区
- 所有业务表带 workspace_id TEXT NOT NULL DEFAULT 'demo'
- events 只追加：本模块不提供任何 update/delete 事件的入口
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable, Sequence

from config import settings
from core.errors import DBError

_local = threading.local()

DDL: tuple[str, ...] = (
    # 工作区
    """
    CREATE TABLE IF NOT EXISTS workspaces (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        created_at  TEXT NOT NULL,
        is_test     INTEGER NOT NULL DEFAULT 1
    )
    """,
    # 商品档案
    """
    CREATE TABLE IF NOT EXISTS products (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        source_type  TEXT NOT NULL DEFAULT 'manual',
        source_ref   TEXT,
        title        TEXT NOT NULL,
        title_en     TEXT,
        category_id  TEXT,
        cost_cny     TEXT,
        weight_g     INTEGER,
        dims_json    TEXT,
        status       TEXT NOT NULL DEFAULT 'draft',
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS product_fields (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        product_id   INTEGER NOT NULL,
        key          TEXT NOT NULL,
        value        TEXT,
        unit         TEXT,
        source       TEXT NOT NULL DEFAULT 'manual',
        confidence   REAL,
        updated_by   TEXT,
        evidence     TEXT,
        updated_at   TEXT NOT NULL
    )
    """,
    # 素材与血缘
    """
    CREATE TABLE IF NOT EXISTS media_assets (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        product_id   INTEGER,
        kind         TEXT NOT NULL DEFAULT 'image',
        path         TEXT NOT NULL,
        phash        TEXT,
        origin       TEXT NOT NULL DEFAULT 'own',
        license_note TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS asset_lineage (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id    TEXT NOT NULL DEFAULT 'demo',
        asset_id        INTEGER NOT NULL,
        parent_asset_id INTEGER,
        op              TEXT NOT NULL,
        model           TEXT,
        prompt          TEXT,
        created_at      TEXT NOT NULL
    )
    """,
    # 账号与店铺
    """
    CREATE TABLE IF NOT EXISTS accounts (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        platform     TEXT NOT NULL DEFAULT 'tiktok',
        handle       TEXT,
        env_profile  TEXT,
        status       TEXT NOT NULL DEFAULT 'active',
        is_test      INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stores (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        platform     TEXT NOT NULL DEFAULT 'tiktok',
        shop_id      TEXT NOT NULL,
        region       TEXT NOT NULL DEFAULT 'US',
        auth_ref     TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1
    )
    """,
    # Listing
    """
    CREATE TABLE IF NOT EXISTS listings (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        product_id    INTEGER NOT NULL,
        store_id      INTEGER,
        lang          TEXT NOT NULL DEFAULT 'en',
        title         TEXT,
        bullets_json  TEXT,
        desc          TEXT,
        category_path TEXT,
        status        TEXT NOT NULL DEFAULT 'draft',
        precheck_json TEXT,
        updated_at    TEXT NOT NULL
    )
    """,
    # 发布
    """
    CREATE TABLE IF NOT EXISTS publish_jobs (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        content_type  TEXT NOT NULL,
        ref_id        TEXT,
        account_id    INTEGER,
        channel       TEXT NOT NULL DEFAULT 'api',
        scheduled_at  TEXT,
        status        TEXT NOT NULL DEFAULT 'draft',
        platform_ref  TEXT,
        evidence_path TEXT,
        error_code    TEXT,
        attempts      INTEGER NOT NULL DEFAULT 0
    )
    """,
    # 内容
    """
    CREATE TABLE IF NOT EXISTS content_items (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id     TEXT NOT NULL DEFAULT 'demo',
        product_id       INTEGER,
        type             TEXT NOT NULL,
        title            TEXT,
        script_json      TEXT,
        storyboard_json  TEXT,
        asset_ids_json   TEXT,
        status           TEXT NOT NULL DEFAULT 'draft',
        ai_disclosed     INTEGER NOT NULL DEFAULT 0
    )
    """,
    # 资金
    """
    CREATE TABLE IF NOT EXISTS finance_accounts (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        provider     TEXT NOT NULL DEFAULT 'other',
        currency     TEXT NOT NULL DEFAULT 'USD',
        balance      TEXT,
        updated_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS finance_entries (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        account_id   INTEGER,
        direction    TEXT NOT NULL,
        amount       TEXT NOT NULL,
        currency     TEXT NOT NULL DEFAULT 'USD',
        fx_rate      TEXT,
        fee          TEXT,
        ref_type     TEXT NOT NULL DEFAULT 'other',
        ref_id       TEXT,
        occurred_at  TEXT NOT NULL,
        is_test      INTEGER NOT NULL DEFAULT 1
    )
    """,
    # 指标
    """
    CREATE TABLE IF NOT EXISTS metrics_daily (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        store_id     INTEGER,
        product_id   INTEGER,
        date         TEXT NOT NULL,
        views        INTEGER,
        orders       INTEGER,
        gmv          TEXT,
        ad_spend     TEXT,
        ad_gmv       TEXT,
        refunds      TEXT,
        source       TEXT,
        fetched_at   TEXT NOT NULL
    )
    """,
    # 任务与事件
    """
    CREATE TABLE IF NOT EXISTS tasks (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        type         TEXT NOT NULL,
        payload_json TEXT,
        status       TEXT NOT NULL DEFAULT 'pending',
        attempts     INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        type         TEXT NOT NULL,
        ref_type     TEXT,
        ref_id       TEXT,
        payload_json TEXT,
        actor        TEXT NOT NULL DEFAULT 'system',
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS llm_calls (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        task_type     TEXT NOT NULL,
        model         TEXT,
        input_tokens  INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0,
        latency_ms    INTEGER NOT NULL DEFAULT 0,
        ok            INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL
    )
    """,
)

INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_products_ws_status ON products(workspace_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_product_fields_product ON product_fields(product_id, key)",
    "CREATE INDEX IF NOT EXISTS idx_media_assets_product ON media_assets(workspace_id, product_id)",
    "CREATE INDEX IF NOT EXISTS idx_asset_lineage_asset ON asset_lineage(asset_id)",
    "CREATE INDEX IF NOT EXISTS idx_listings_product ON listings(product_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_publish_jobs_ws_status ON publish_jobs(workspace_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_metrics_daily_date ON metrics_daily(workspace_id, date)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, id)",
    "CREATE INDEX IF NOT EXISTS idx_events_created ON events(workspace_id, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_events_type ON events(type)",
    "CREATE INDEX IF NOT EXISTS idx_llm_calls_created ON llm_calls(workspace_id, id DESC)",
)

LEGACY_TABLE_NAMES: tuple[str, ...] = (
    "workspaces", "products", "product_fields", "media_assets", "asset_lineage",
    "accounts", "stores", "listings", "publish_jobs", "content_items",
    "finance_accounts", "finance_entries", "metrics_daily", "tasks", "events", "llm_calls",
)

# v2 之后对外暴露的完整表清单：旧 16 张 + 4.2/4.3 新表，去重保序。
from core.schema_v2 import ALL_TABLES as _V2_TABLES  # noqa: E402

TABLE_NAMES: tuple[str, ...] = tuple(dict.fromkeys(LEGACY_TABLE_NAMES + _V2_TABLES))


def now_iso() -> str:
    """ISO8601 带时区，精确到秒，符合契约第四节时间约定。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    """每线程一条连接；WAL + 外键 + 30s 忙等。"""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        return conn
    path = settings.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = sqlite3.connect(str(path), timeout=30.0)
    except sqlite3.Error as exc:  # pragma: no cover - 磁盘/权限问题
        raise DBError(f"打不开数据库：{path}", "确认外接硬盘还挂着、目录可写") from exc
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")
    _local.conn = conn
    return conn


def close_thread_connection() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        finally:
            _local.conn = None


def reset_connections() -> None:
    """测试切库时用：把当前线程连接丢掉。"""
    close_thread_connection()


@contextmanager
def tx():
    """写事务：BEGIN IMMEDIATE，异常回滚。"""
    conn = connect()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def query(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    try:
        cur = connect().execute(sql, tuple(params or ()))
        return [dict(row) for row in cur.fetchall()]
    except sqlite3.Error as exc:
        raise DBError(f"查询失败：{exc}", "检查 SQL 与表结构；详情看服务端日志") from exc


def query_one(sql: str, params: Sequence[Any] | None = None) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: Sequence[Any] | None = None, conn: sqlite3.Connection | None = None) -> int:
    """单条写，返回 lastrowid。"""
    try:
        target = conn or connect()
        cur = target.execute(sql, tuple(params or ()))
        if conn is None:
            target.commit()
        return int(cur.lastrowid or 0)
    except sqlite3.Error as exc:
        raise DBError(f"写入失败：{exc}", "看服务端日志；必要时用 migrate() 重建") from exc


def execute_many(sql: str, rows: Iterable[Sequence[Any]]) -> int:
    try:
        conn = connect()
        cur = conn.executemany(sql, [tuple(r) for r in rows])
        conn.commit()
        return int(cur.rowcount or 0)
    except sqlite3.Error as exc:
        raise DBError(f"批量写入失败：{exc}", "看服务端日志") from exc


def table_info(table: str) -> list[dict]:
    return query(f"PRAGMA table_info({table})")


def table_counts() -> dict:
    counts = {}
    for name in TABLE_NAMES:
        row = query_one(f"SELECT COUNT(*) AS n FROM {name}")
        counts[name] = int(row["n"]) if row else 0
    return counts


def init_db() -> None:
    """建库建表 + 确保默认工作区存在。可反复调用（idempotent）。"""
    settings.ensure_dirs()
    conn = connect()
    try:
        for ddl in DDL:
            conn.execute(ddl)
        for idx in INDEXES:
            conn.execute(idx)
        conn.commit()
    except sqlite3.Error as exc:
        raise DBError(f"建表失败：{exc}", "确认 data/ 目录可写；删掉坏库重跑 init_db()") from exc

    seed = query_one("SELECT id FROM workspaces WHERE id = ?", (settings.DEFAULT_WORKSPACE,))
    if not seed:
        execute(
            "INSERT INTO workspaces (id, name, created_at, is_test) VALUES (?, ?, ?, 1)",
            (settings.DEFAULT_WORKSPACE, "演示工作区", now_iso()),
        )


def migrate() -> dict:
    """执行 v2 数据层迁移（幂等）。启动时自动建齐 4.2 + 4.3 的表。

    - 先 init_db() 建旧库 16 表（兼容既有模块），再由 schema_v2 补列/建新表；
    - 迁移前自动备份到 data/backups/workbench_YYYYMMDD_HHMM.db；
    - 失败回滚并把异常抛给调用方，服务不应带着半套表启动。
    """
    init_db()
    from core import schema_v2  # 延迟导入，避免 db <-> schema_v2 循环

    conn = connect()
    return schema_v2.apply(conn, settings.DB_PATH, backup=True)
