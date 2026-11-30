"""v2 数据层：22 张核心表（原文 4.2 共 23 行，含 workspaces）+ 4.3 辅助表。

设计口径（严格按总纲第 4 章）：
- 一个对象一张主表；状态（status）与平台事实（remote_status）分开；
- 所有列表带 workspace_id / created_at / updated_at（原文 4.1）；
- 金额一律 TEXT 存 DECIMAL 字符串，重量 g、尺寸 mm，时间 ISO8601；
- JSON 一律 TEXT；NULL 表示未知，0 只表示真实的零；
- 所有新写入默认 is_test=1，旧库数据原样保留；
- 新列只 ALTER TABLE ADD COLUMN，不重建表；迁移前备份，失败回滚并停止。

本模块不 import core.db，避免循环依赖；只接受 sqlite3.Connection。
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
VERSION = 3
SCHEMA_NOTE = "v3 数据层：v2 核心表 + 货源来源字段（v2 任务补列）"

# 4.2 原文表格实际 23 行；其中 accounts 在 4.3 再次出现，按 22 个业务域计数。
CORE_TABLES: tuple[str, ...] = (
    "workspaces",
    "products",
    "product_fields",
    "product_images",
    "product_variants",
    "media_assets",
    "asset_lineage",
    "sourcing_offers",
    "sourcing_batches",
    "suppliers",
    "selection_runs",
    "selection_cards",
    "tiktok_categories",
    "tiktok_products",
    "listings",
    "listing_events",
    "accounts",
    "publish_plans",
    "publish_plan_events",
    "productions",
    "image_sets",
    "image_set_assets",
    "metrics_daily",
)

AUX_TABLES: tuple[str, ...] = (
    "reference_collections",
    "reference_items",
    "reference_snapshots",
    "image_batches",
    "image_generations",
    "image_edits",
    "image_publications",
    "video_snapshots",
    "video_items",
    "video_cases",
    "patterns",
    "stores",
    "finance_accounts",
    "finance_entries",
    "tasks",
    "events",
    "llm_calls",
)

ALL_TABLES: tuple[str, ...] = CORE_TABLES + AUX_TABLES

# 旧库已有、但 v2 要求补齐的列（ALTER TABLE ADD COLUMN，不重建）
ADD_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "products": (
        ("title_en", "TEXT"),
        ("description", "TEXT"),
        ("detail_url", "TEXT"),
        ("brand", "TEXT"),
        ("attributes_json", "TEXT"),
        ("unit", "TEXT"),
        ("pack_qty", "INTEGER"),
        ("package_weight_g", "INTEGER"),
        ("dims_mm_json", "TEXT"),
        ("tiktok_category_id", "TEXT"),
        ("completeness", "INTEGER"),
        ("locked_fields_json", "TEXT"),
        ("locked_at", "TEXT"),
        ("updated_by", "TEXT"),
    ),
    "product_fields": (
        ("unit", "TEXT"),
        ("updated_by", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "media_assets": (
        ("status", "TEXT NOT NULL DEFAULT 'source'"),
        ("width", "INTEGER"),
        ("height", "INTEGER"),
        ("sha256", "TEXT"),
        ("sort", "INTEGER NOT NULL DEFAULT 0"),
        ("batch_id", "INTEGER"),
        ("account_handle", "TEXT"),
        ("ai_disclosed", "INTEGER NOT NULL DEFAULT 0"),
        ("qa_json", "TEXT"),
        ("updated_at", "TEXT"),
    ),
    "asset_lineage": (
        ("source_json", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "listings": (
        ("sku", "TEXT"),
        ("readiness", "INTEGER"),
        ("payload_json", "TEXT"),
        ("tiktok_product_id", "TEXT"),
        ("sku_variants_json", "TEXT"),
        ("images_json", "TEXT"),
        ("compliance_json", "TEXT"),
        ("version", "INTEGER NOT NULL DEFAULT 1"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "accounts": (
        ("label", "TEXT"),
        ("daily_limit", "INTEGER"),
        ("timezone", "TEXT"),
        ("updated_at", "TEXT"),
    ),
    "stores": (
        ("name", "TEXT"),
        ("status", "TEXT NOT NULL DEFAULT 'active'"),
        ("timezone", "TEXT"),
        ("updated_at", "TEXT"),
    ),
    "finance_accounts": (
        ("name", "TEXT"),
        ("account_ref", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "finance_entries": (
        ("description", "TEXT"),
        ("source_entry_id", "TEXT"),
        ("cost_card_id", "INTEGER"),
        ("reconcile_status", "TEXT NOT NULL DEFAULT 'pending'"),
        ("matched_entry_id", "INTEGER"),
    ),
    "metrics_daily": (
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
        ("updated_at", "TEXT"),
    ),
    "tasks": (
        ("priority", "INTEGER NOT NULL DEFAULT 5"),
        ("result_json", "TEXT"),
        ("error", "TEXT"),
        ("started_at", "TEXT"),
        ("finished_at", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "events": (
        ("entity_type", "TEXT"),
        ("entity_id", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "llm_calls": (
        ("channel", "TEXT"),
        ("cost", "TEXT"),
        ("mock", "INTEGER NOT NULL DEFAULT 0"),
        ("error", "TEXT"),
        ("request_json", "TEXT"),
        ("response_json", "TEXT"),
        ("params_json", "TEXT"),
        ("prompt_hash", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "publish_jobs": (
        ("remote_status", "TEXT"),
        ("evidence_json", "TEXT"),
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
    "content_items": (
        ("is_test", "INTEGER NOT NULL DEFAULT 1"),
    ),
}
    # 注意：上面块结束后不能有逗号，dict 字面量在下方继续。

ADD_COLUMNS["workspaces"] = (("updated_at", "TEXT"),)
ADD_COLUMNS["sourcing_offers"] = (
    ("category_path", "TEXT"),
    ("category_id", "TEXT"),
    ("packaging", "TEXT"),
    ("pack_qty", "INTEGER"),
    ("video_url", "TEXT"),
    ("price_note", "TEXT"),
    ("fields_source_json", "TEXT"),
    ("dims_json", "TEXT"),
    ("source_type", "TEXT NOT NULL DEFAULT '1688'"),
    ("adapter", "TEXT"),
)
ADD_COLUMNS["sourcing_batches"] = (
    ("mode", "TEXT"),
    ("rejected", "INTEGER NOT NULL DEFAULT 0"),
    ("collected_at", "TEXT"),
    ("actor", "TEXT NOT NULL DEFAULT 'api'"),
)
ADD_COLUMNS["suppliers"] = (
    ("source_mode", "TEXT NOT NULL DEFAULT 'fixture'"),
    ("collected_at", "TEXT"),
    ("raw_json", "TEXT"),
    ("score_json", "TEXT"),
)
ADD_COLUMNS["product_fields"] = ADD_COLUMNS["product_fields"] + (("evidence", "TEXT"),)

# 新表 DDL。所有新表统一 is_test=1，不写真实数据。
CREATE_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS product_images (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        product_id   INTEGER NOT NULL,
        role         TEXT NOT NULL DEFAULT 'main',
        local_path   TEXT NOT NULL,
        width        INTEGER,
        height       INTEGER,
        sha256       TEXT,
        sort         INTEGER NOT NULL DEFAULT 0,
        phash        TEXT,
        source_url   TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS product_variants (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        product_id   INTEGER NOT NULL,
        variant_name TEXT,
        merchant_sku TEXT,
        stock        INTEGER,
        price        TEXT,
        promo_price  TEXT,
        position     INTEGER NOT NULL DEFAULT 0,
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sourcing_offers (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id      TEXT NOT NULL DEFAULT 'demo',
        offer_id          TEXT NOT NULL,
        detail_url        TEXT,
        title             TEXT,
        title_en          TEXT,
        category_path     TEXT,
        category_id       TEXT,
        supplier_id       TEXT,
        supplier_name     TEXT,
        price_ladder_json TEXT,
        price_min         TEXT,
        price_max         TEXT,
        sample_price      TEXT,
        currency          TEXT NOT NULL DEFAULT 'CNY',
        moq               INTEGER,
        stock             INTEGER,
        stock_json        TEXT,
        freight_json      TEXT,
        weight_g          INTEGER,
        dims_mm_json      TEXT,
        dims_json         TEXT,
        ship_from         TEXT,
        ship_48h          INTEGER,
        dropship          INTEGER,
        cross_border      INTEGER,
        packaging         TEXT,
        pack_qty          INTEGER,
        attributes_json   TEXT,
        main_images_json  TEXT,
        detail_images_json TEXT,
        video_url         TEXT,
        price_note        TEXT,
        raw_json          TEXT,
        fields_source_json TEXT,
        missing_json      TEXT,
        status            TEXT NOT NULL DEFAULT 'candidate',
        source_type       TEXT NOT NULL DEFAULT '1688',
        adapter           TEXT,
        source_mode       TEXT NOT NULL DEFAULT 'fixture',
        collected_at      TEXT,
        is_test           INTEGER NOT NULL DEFAULT 1,
        created_at        TEXT NOT NULL,
        updated_at        TEXT NOT NULL,
        UNIQUE (workspace_id, offer_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sourcing_batches (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        adapter      TEXT NOT NULL,
        ref          TEXT,
        total        INTEGER NOT NULL DEFAULT 0,
        created      INTEGER NOT NULL DEFAULT 0,
        updated      INTEGER NOT NULL DEFAULT 0,
        skipped      INTEGER NOT NULL DEFAULT 0,
        conflict     INTEGER NOT NULL DEFAULT 0,
        rejected     INTEGER NOT NULL DEFAULT 0,
        missing_json TEXT,
        mode         TEXT,
        collected_at TEXT,
        actor        TEXT NOT NULL DEFAULT 'api',
        status       TEXT NOT NULL DEFAULT 'done',
        started_at   TEXT,
        finished_at  TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS suppliers (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id     TEXT NOT NULL DEFAULT 'demo',
        supplier_id      TEXT,
        name             TEXT NOT NULL,
        company_name     TEXT,
        seller_nick      TEXT,
        shop_url         TEXT,
        location         TEXT,
        rating           REAL,
        rating_json      TEXT,
        supplier_score   REAL,
        repeat_rate      REAL,
        ship_48h         INTEGER,
        dropship         INTEGER,
        cross_border     INTEGER,
        years            INTEGER,
        response_rate    REAL,
        dispute_rate     REAL,
        certificates_json TEXT,
        source_mode      TEXT NOT NULL DEFAULT 'fixture',
        collected_at     TEXT,
        raw_json         TEXT,
        score_json       TEXT,
        is_test          INTEGER NOT NULL DEFAULT 1,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS selection_runs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        weights_json TEXT,
        rates_json   TEXT,
        inputs_hash  TEXT NOT NULL,
        status       TEXT NOT NULL DEFAULT 'done',
        cards_count  INTEGER NOT NULL DEFAULT 0,
        created_by   TEXT NOT NULL DEFAULT 'system',
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS selection_cards (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id     TEXT NOT NULL DEFAULT 'demo',
        run_id           INTEGER NOT NULL,
        product_id       INTEGER NOT NULL,
        offer_id         TEXT,
        costs_json       TEXT,
        break_even       TEXT,
        market_price     TEXT,
        suggested_price  TEXT,
        scores_json      TEXT,
        total            REAL,
        decision         TEXT NOT NULL DEFAULT 'watch',
        reason           TEXT,
        inputs_hash      TEXT,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL,
        is_test          INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tiktok_categories (
        id           TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        parent_id    TEXT,
        name         TEXT NOT NULL,
        level        INTEGER,
        is_leaf      INTEGER NOT NULL DEFAULT 0,
        path         TEXT,
        synced_at    TEXT,
        raw_json     TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tiktok_products (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        product_id   INTEGER,
        shop_id      TEXT,
        region       TEXT,
        title        TEXT,
        status       TEXT,
        stock        INTEGER,
        price_min    TEXT,
        sku_count    INTEGER,
        raw_json     TEXT,
        synced_at    TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS listing_events (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        listing_id   INTEGER NOT NULL,
        event        TEXT NOT NULL,
        detail       TEXT,
        payload_json TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS publish_plans (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id        TEXT NOT NULL DEFAULT 'demo',
        plan_no             TEXT,
        content_type        TEXT NOT NULL,
        platform            TEXT NOT NULL DEFAULT 'tiktok',
        account_handle      TEXT NOT NULL,
        product_id          INTEGER,
        tiktok_product_id   TEXT,
        product_name        TEXT,
        media_json          TEXT,
        caption             TEXT,
        translation_zh      TEXT,
        hashtags_json       TEXT,
        music_mode          TEXT,
        music_title         TEXT,
        music_author        TEXT,
        music_status        TEXT,
        commercial_disclosure TEXT,
        ai_label            TEXT,
        status              TEXT NOT NULL DEFAULT 'draft',
        remote_status       TEXT NOT NULL DEFAULT 'unsubmitted',
        scheduled_at        TEXT,
        scheduled_timezone  TEXT,
        remote_scheduled_at TEXT,
        published_at        TEXT,
        evidence_json       TEXT,
        evidence            TEXT,
        version             INTEGER NOT NULL DEFAULT 1,
        is_test             INTEGER NOT NULL DEFAULT 1,
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS publish_plan_events (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        plan_id      INTEGER NOT NULL,
        event_type   TEXT NOT NULL,
        payload_json TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS productions (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        production_no TEXT,
        product_id    INTEGER,
        stage         TEXT NOT NULL DEFAULT 'brief',
        status        TEXT NOT NULL DEFAULT 'draft',
        prompt_id     TEXT,
        video_id      TEXT,
        spec_json     TEXT,
        brief_json    TEXT,
        direction_json TEXT,
        qa_json       TEXT,
        blocked_reason TEXT,
        is_test       INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_sets (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id        TEXT NOT NULL DEFAULT 'demo',
        product_id          INTEGER NOT NULL,
        hero_asset_id       INTEGER,
        status              TEXT NOT NULL DEFAULT 'draft',
        source_item_ids_json TEXT,
        title               TEXT,
        version             INTEGER NOT NULL DEFAULT 1,
        is_test             INTEGER NOT NULL DEFAULT 1,
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_set_assets (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        set_id       INTEGER NOT NULL,
        asset_id     INTEGER NOT NULL,
        ordinal      INTEGER NOT NULL DEFAULT 0,
        role         TEXT NOT NULL DEFAULT 'main',
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL,
        UNIQUE (set_id, ordinal)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reference_collections (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        collection_id TEXT,
        name          TEXT NOT NULL,
        queries_json  TEXT,
        status        TEXT NOT NULL DEFAULT 'collecting',
        import_status TEXT NOT NULL DEFAULT 'idle',
        import_total  INTEGER NOT NULL DEFAULT 0,
        import_done   INTEGER NOT NULL DEFAULT 0,
        is_test       INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reference_items (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id      TEXT NOT NULL DEFAULT 'demo',
        collection_id     INTEGER,
        post_id           TEXT NOT NULL,
        shortcode         TEXT,
        post_url          TEXT,
        account_handle    TEXT,
        account_followers INTEGER,
        media_type        TEXT,
        media_count       INTEGER,
        caption           TEXT,
        hashtags_json     TEXT,
        tagged_products_json TEXT,
        audio_title       TEXT,
        like_count        INTEGER,
        comment_count     INTEGER,
        save_count        INTEGER,
        share_count       INTEGER,
        posted_at         TEXT,
        thumbnail_url     TEXT,
        local_path        TEXT,
        width             INTEGER,
        height            INTEGER,
        aspect_ratio      REAL,
        phash             TEXT,
        dhash             TEXT,
        heat_score        REAL,
        velocity_score    REAL,
        engagement_score  REAL,
        rank_score        REAL,
        editable_score    REAL,
        category_tag      TEXT,
        scene_tags        TEXT,
        style_tags        TEXT,
        color_tags        TEXT,
        hook_tag          TEXT,
        rights_status     TEXT NOT NULL DEFAULT 'unknown',
        rights_note       TEXT,
        copyright_status  TEXT NOT NULL DEFAULT 'unknown',
        status            TEXT NOT NULL DEFAULT 'new',
        is_test           INTEGER NOT NULL DEFAULT 1,
        created_at        TEXT NOT NULL,
        updated_at        TEXT NOT NULL,
        UNIQUE (workspace_id, post_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reference_snapshots (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id  TEXT NOT NULL DEFAULT 'demo',
        item_id       INTEGER NOT NULL,
        query         TEXT,
        like_count    INTEGER,
        comment_count INTEGER,
        save_count    INTEGER,
        share_count   INTEGER,
        heat_score    REAL,
        captured_at   TEXT NOT NULL,
        source        TEXT,
        raw_json      TEXT,
        is_test       INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_batches (
        id                 INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id       TEXT NOT NULL DEFAULT 'demo',
        product_id         INTEGER NOT NULL,
        account_handle     TEXT,
        base_item_ids_json TEXT,
        base_asset_ids_json TEXT,
        conversation_id    TEXT,
        prompt             TEXT,
        prompt_zh          TEXT,
        model              TEXT,
        total              INTEGER NOT NULL DEFAULT 0,
        done               INTEGER NOT NULL DEFAULT 0,
        status             TEXT NOT NULL DEFAULT 'queued',
        progress_json      TEXT,
        result_json        TEXT,
        error              TEXT,
        is_test            INTEGER NOT NULL DEFAULT 1,
        created_at         TEXT NOT NULL,
        updated_at         TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_generations (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id    TEXT NOT NULL DEFAULT 'demo',
        batch_id        INTEGER,
        base_asset_id   INTEGER,
        prompt          TEXT,
        model           TEXT,
        output_asset_id INTEGER,
        status          TEXT NOT NULL DEFAULT 'queued',
        mock            INTEGER NOT NULL DEFAULT 1,
        trace_json      TEXT,
        error           TEXT,
        started_at      TEXT,
        finished_at     TEXT,
        is_test         INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_edits (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id    TEXT NOT NULL DEFAULT 'demo',
        parent_asset_id INTEGER NOT NULL,
        region_json     TEXT,
        prompt          TEXT,
        output_asset_id INTEGER,
        status          TEXT NOT NULL DEFAULT 'queued',
        is_test         INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS image_publications (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id    TEXT NOT NULL DEFAULT 'demo',
        asset_id        INTEGER NOT NULL,
        set_id          INTEGER,
        account_handle  TEXT,
        publish_plan_id INTEGER,
        published_at    TEXT,
        post_url        TEXT,
        evidence_json   TEXT,
        is_test         INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS video_snapshots (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        keyword      TEXT NOT NULL,
        region       TEXT,
        batch_ref    TEXT,
        total        INTEGER NOT NULL DEFAULT 0,
        status       TEXT NOT NULL DEFAULT 'done',
        raw_json     TEXT,
        is_test      INTEGER NOT NULL DEFAULT 1,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS video_items (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id      TEXT NOT NULL DEFAULT 'demo',
        snapshot_id       INTEGER,
        video_id          TEXT,
        url               TEXT NOT NULL,
        author            TEXT,
        author_followers  INTEGER,
        likes             INTEGER,
        comments          INTEGER,
        shares            INTEGER,
        saves             INTEGER,
        cover_path        TEXT,
        phash             TEXT,
        duration_s        REAL,
        posted_at         TEXT,
        caption           TEXT,
        hashtags_json     TEXT,
        heat_score        REAL,
        raw_json          TEXT,
        is_test           INTEGER NOT NULL DEFAULT 1,
        created_at        TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS video_cases (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id        TEXT NOT NULL DEFAULT 'demo',
        video_item_id       INTEGER,
        hook                TEXT,
        structure_json      TEXT,
        selling_points_json TEXT,
        evidence_json       TEXT,
        cta                 TEXT,
        credibility         TEXT NOT NULL DEFAULT 'unknown',
        notes               TEXT,
        is_test             INTEGER NOT NULL DEFAULT 1,
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS patterns (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id        TEXT NOT NULL DEFAULT 'demo',
        name                TEXT NOT NULL,
        definition          TEXT,
        recipe_json         TEXT,
        support_count       INTEGER NOT NULL DEFAULT 0,
        median_metrics_json TEXT,
        status              TEXT NOT NULL DEFAULT 'candidate',
        is_test             INTEGER NOT NULL DEFAULT 1,
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL
    )
    """,
)

INDEX_STATEMENTS: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_products_ws_status_v2 ON products(workspace_id, status, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_product_fields_product_v2 ON product_fields(product_id, key)",
    "CREATE INDEX IF NOT EXISTS idx_product_images_product ON product_images(workspace_id, product_id, sort)",
    "CREATE INDEX IF NOT EXISTS idx_product_variants_product ON product_variants(workspace_id, product_id, position)",
    "CREATE INDEX IF NOT EXISTS idx_media_assets_ws_status ON media_assets(workspace_id, status, product_id)",
    "CREATE INDEX IF NOT EXISTS idx_sourcing_offers_status ON sourcing_offers(workspace_id, status, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_sourcing_offers_supplier ON sourcing_offers(workspace_id, supplier_id)",
    "CREATE INDEX IF NOT EXISTS idx_sourcing_batches_ref ON sourcing_batches(workspace_id, adapter, ref)",
    "CREATE INDEX IF NOT EXISTS idx_suppliers_score ON suppliers(workspace_id, supplier_score)",
    "CREATE INDEX IF NOT EXISTS idx_selection_runs_hash ON selection_runs(workspace_id, inputs_hash)",
    "CREATE INDEX IF NOT EXISTS idx_selection_cards_run ON selection_cards(workspace_id, run_id, decision)",
    "CREATE INDEX IF NOT EXISTS idx_tiktok_categories_parent ON tiktok_categories(parent_id, level)",
    "CREATE INDEX IF NOT EXISTS idx_tiktok_products_product ON tiktok_products(workspace_id, product_id)",
    "CREATE INDEX IF NOT EXISTS idx_listings_ws_status_v2 ON listings(workspace_id, status, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_listing_events_listing ON listing_events(workspace_id, listing_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_accounts_platform ON accounts(workspace_id, platform, handle)",
    "CREATE INDEX IF NOT EXISTS idx_publish_plans_status ON publish_plans(workspace_id, status, remote_status, scheduled_at)",
    "CREATE INDEX IF NOT EXISTS idx_publish_plan_events_plan ON publish_plan_events(workspace_id, plan_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_productions_stage ON productions(workspace_id, stage, status)",
    "CREATE INDEX IF NOT EXISTS idx_image_sets_product ON image_sets(workspace_id, product_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_image_set_assets_order ON image_set_assets(set_id, ordinal)",
    "CREATE INDEX IF NOT EXISTS idx_reference_items_post ON reference_items(workspace_id, post_id)",
    "CREATE INDEX IF NOT EXISTS idx_reference_items_phash ON reference_items(workspace_id, phash)",
    "CREATE INDEX IF NOT EXISTS idx_reference_snapshots_item ON reference_snapshots(workspace_id, item_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_image_batches_product ON image_batches(workspace_id, product_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_image_generations_batch ON image_generations(workspace_id, batch_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_image_edits_parent ON image_edits(workspace_id, parent_asset_id)",
    "CREATE INDEX IF NOT EXISTS idx_image_publications_asset ON image_publications(workspace_id, asset_id)",
    "CREATE INDEX IF NOT EXISTS idx_video_snapshots_keyword ON video_snapshots(workspace_id, keyword, id)",
    "CREATE INDEX IF NOT EXISTS idx_video_items_snapshot ON video_items(workspace_id, snapshot_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_video_items_phash ON video_items(workspace_id, phash)",
    "CREATE INDEX IF NOT EXISTS idx_video_cases_item ON video_cases(workspace_id, video_item_id)",
    "CREATE INDEX IF NOT EXISTS idx_patterns_support ON patterns(workspace_id, support_count)",
    "CREATE INDEX IF NOT EXISTS idx_finance_entries_account ON finance_entries(workspace_id, account_id, occurred_at)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_status_v2 ON tasks(workspace_id, status, id)",
    "CREATE INDEX IF NOT EXISTS idx_events_entity ON events(workspace_id, entity_type, entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_llm_calls_task ON llm_calls(workspace_id, task_type, id DESC)",
)

# 关键字段验收清单：声明式，迁移后逐列核对。
KEY_COLUMNS: dict[str, tuple[str, ...]] = {
    "sourcing_offers": ("price_ladder_json", "moq", "freight_json"),
    "selection_cards": ("costs_json", "scores_json", "break_even", "decision"),
    "publish_plans": ("remote_status", "evidence", "evidence_json"),
    "productions": ("stage", "spec_json"),
    "image_sets": ("product_id", "hero_asset_id", "status", "source_item_ids_json"),
    "image_set_assets": ("set_id", "asset_id", "ordinal", "role"),
    "reference_items": ("phash", "rights_status", "copyright_status"),
}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def checksum() -> str:
    payload = "\n".join(CREATE_STATEMENTS + INDEX_STATEMENTS)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {row[0] for row in rows}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def missing_schema(conn: sqlite3.Connection) -> dict:
    names = _table_names(conn)
    missing_tables = [t for t in ALL_TABLES if t not in names]
    missing_columns: dict[str, list[str]] = {}
    for table, cols in KEY_COLUMNS.items():
        if table not in names:
            continue
        have = _columns(conn, table)
        lacked = [c for c in cols if c not in have]
        if lacked:
            missing_columns[table] = lacked
    return {"tables": missing_tables, "columns": missing_columns}


def _backup(conn: sqlite3.Connection, db_path: Path) -> Path:
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    target = backup_dir / f"workbench_{stamp}.db"
    if target.exists():
        target = backup_dir / f"workbench_{stamp}_{datetime.now().strftime('%S')}.db"
    dest = sqlite3.connect(str(target))
    try:
        conn.backup(dest)
    finally:
        dest.close()
    return target


def apply(conn: sqlite3.Connection, db_path: Path, backup: bool = True) -> dict:
    """幂等执行 v2 迁移。DDL 全部在一个事务里；失败回滚并抛出。"""
    before = int(conn.execute("PRAGMA user_version").fetchone()[0])
    names = _table_names(conn)
    need = bool(missing_schema(conn)["tables"]) or before < VERSION
    backup_path = None
    if need and backup and db_path.exists() and db_path.stat().st_size > 0:
        backup_path = _backup(conn, db_path)

    applied_tables: list[str] = []
    added_columns: list[str] = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_meta (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                version     INTEGER NOT NULL,
                applied_at  TEXT NOT NULL,
                note        TEXT,
                checksum    TEXT,
                tables_count INTEGER
            )
            """
        )
        # 空库/新机器：先补齐旧库 16 张基础表（与 db.DDL 同一份，不另写一套）
        names_now = _table_names(conn)
        if "products" not in names_now:
            from core import db as legacy_db
            for ddl in legacy_db.DDL:
                conn.execute(ddl)
            names_now = _table_names(conn)

        # 旧表补列：只加不删，不重建
        for table, columns in ADD_COLUMNS.items():
            if table not in names_now:
                continue
            have = _columns(conn, table)
            for name, decl in columns:
                if name in have:
                    continue
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                added_columns.append(f"{table}.{name}")

        for ddl in CREATE_STATEMENTS:
            conn.execute(ddl)

        names_after = _table_names(conn)
        for table in ALL_TABLES:
            if table not in names_after:
                continue
            if table not in names_now:
                applied_tables.append(table)
        for idx in INDEX_STATEMENTS:
            conn.execute(idx)

        if before < VERSION:
            conn.execute(f"PRAGMA user_version={VERSION}")
            conn.execute(
                "INSERT INTO schema_meta (version, applied_at, note, checksum, tables_count) VALUES (?, ?, ?, ?, ?)",
                (VERSION, _now(), SCHEMA_NOTE, checksum(), len(ALL_TABLES)),
            )
        elif missing_schema(conn)["tables"]:
            conn.execute(
                "INSERT INTO schema_meta (version, applied_at, note, checksum, tables_count) VALUES (?, ?, ?, ?, ?)",
                (VERSION, _now(), "补齐缺失表（幂等重跑）", checksum(), len(ALL_TABLES)),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    after = int(conn.execute("PRAGMA user_version").fetchone()[0])
    return {
        "ok": True,
        "from": before,
        "to": after,
        "version": VERSION,
        "applied_tables": applied_tables,
        "added_columns": added_columns,
        "backup": str(backup_path) if backup_path else None,
        "core_tables": len(CORE_TABLES),
        "aux_tables": len(AUX_TABLES),
        "tables": len(ALL_TABLES),
        "missing": missing_schema(conn),
    }


def copy_legacy_data(conn: sqlite3.Connection) -> dict:
    """把旧库可一一对应的数据复制到 v2 表；只增不删，旧表原样保留。

    - m2_selection_runs -> selection_runs
    - m5_video_items    -> video_items
    - m4_image_plans    -> image_batches
    其它旧表没有可靠的 1:1 映射，保持不复制，避免编造关联。
    """
    copied: dict[str, int] = {}
    names = _table_names(conn)
    if "m2_selection_runs" in names and "selection_runs" in names:
        conn.execute(
            """
            INSERT OR IGNORE INTO selection_runs
                (id, workspace_id, weights_json, rates_json, inputs_hash, status, cards_count, created_by, is_test, created_at)
            SELECT id, workspace_id, weights_json, rates_json, inputs_hash, 'done', 0, 'legacy-migration', 1,
                   COALESCE(created_at, ?)
            FROM m2_selection_runs
            """,
            (_now(),),
        )
        copied["selection_runs"] = conn.execute("SELECT COUNT(*) FROM selection_runs").fetchone()[0]
    if "m5_video_items" in names and "video_items" in names:
        conn.execute(
            """
            INSERT OR IGNORE INTO video_items
                (workspace_id, video_id, url, author, likes, comments, shares, saves, cover_path, phash,
                 duration_s, posted_at, raw_json, is_test, created_at)
            SELECT workspace_id, COALESCE(video_id, CAST(id AS TEXT)), COALESCE(url, ''), author, likes, comments,
                   shares, saves, cover_path, phash, duration_s, posted_at, raw_json, 1, COALESCE(created_at, ?)
            FROM m5_video_items
            """,
            (_now(),),
        )
        copied["video_items"] = conn.execute("SELECT COUNT(*) FROM video_items").fetchone()[0]
    if "m4_image_plans" in names and "image_batches" in names:
        conn.execute(
            """
            INSERT OR IGNORE INTO image_batches
                (id, workspace_id, product_id, account_handle, prompt, model, total, done, status, is_test, created_at, updated_at)
            SELECT id, workspace_id, product_id, account_handle, prompt, model, COALESCE(total, 0), COALESCE(done, 0),
                   COALESCE(status, 'queued'), 1, COALESCE(created_at, ?), COALESCE(created_at, ?)
            FROM m4_image_plans
            """,
            (_now(), _now()),
        )
        copied["image_batches"] = conn.execute("SELECT COUNT(*) FROM image_batches").fetchone()[0]
    return copied


def verify(conn: sqlite3.Connection) -> dict:
    missing = missing_schema(conn)
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ALL_TABLES if t in _table_names(conn)}
    return {
        "ok": not missing["tables"] and not missing["columns"],
        "core_tables": len(CORE_TABLES),
        "aux_tables": len(AUX_TABLES),
        "tables": len(counts),
        "missing": missing,
        "counts": counts,
    }
