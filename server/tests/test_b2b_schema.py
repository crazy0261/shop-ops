"""B2B 票 01：五张 lst_ 表、库层约束与索引。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings

# 教程 03 附录 A：字段白名单，多一列少一列都不许。
APPENDIX_A_COLUMNS = {
    "lst_listings": {
        "id", "store_id", "product_id", "title", "status", "version",
        "category_leaf", "price", "currency", "language", "source_snapshot",
    },
    "lst_listing_versions": {
        "id", "listing_id", "version", "payload", "changed_by_kind", "created_at",
    },
    "lst_prechecks": {
        "id", "target_type", "target_id", "version", "items", "passed", "created_at",
    },
    "lst_category_maps": {
        "id", "internal_path", "platform_leaf", "verified", "verified_at",
    },
    "lst_queue_items": {
        "id", "store_id", "listing_id", "seq", "status", "interval_sec",
        "attempts", "last_error", "lease_until",
    },
}

LISTING_STATUSES = ("draft", "prechecked", "ready", "submitted", "online", "rejected", "paused")
QUEUE_STATUSES = ("needs_work", "queued", "uploading", "listed", "failed", "paused")

EXPECTED_INDEXES = {
    "ux_lst_listings_store_product",
    "ix_lst_listings_store_status",
    "ux_lst_listings_store_id",
    "ux_lst_listing_versions_listing_version",
    "ux_lst_prechecks_target_version",
    "ux_lst_category_maps_path",
    "ix_lst_queue_items_store_seq",
    "ux_lst_queue_items_in_queue",
    "ux_lst_queue_items_store_uploading",
}


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "L" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('上架店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def _product(conn: psycopg.Connection) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES ('上架商品') RETURNING id"
    ).fetchone()[0]


def _listing(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    status: str = "draft",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO lst_listings (store_id, product_id, title, status)
        VALUES (%s, %s, 'Listing 标题', %s)
        RETURNING id
        """,
        (store_id, product_id, status),
    ).fetchone()[0]


def _queue(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    listing_id: uuid.UUID,
    status: str = "queued",
    interval_sec: int = 20,
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO lst_queue_items (store_id, listing_id, seq, status, interval_sec)
        VALUES (%s, %s, 1, %s, %s)
        RETURNING id
        """,
        (store_id, listing_id, status, interval_sec),
    ).fetchone()[0]


def test_five_tables_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert set(APPENDIX_A_COLUMNS) <= names


def test_columns_match_appendix_a(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        """
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = ANY(%s)
        """,
        (list(APPENDIX_A_COLUMNS),),
    ).fetchall()
    actual: dict[str, set[str]] = {table: set() for table in APPENDIX_A_COLUMNS}
    for table, column in rows:
        actual[table].add(column)
    assert actual == APPENDIX_A_COLUMNS


def test_listing_store_is_not_null(conn: psycopg.Connection) -> None:
    row = conn.execute(
        """
        SELECT is_nullable FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'lst_listings' AND column_name = 'store_id'
        """
    ).fetchone()
    assert row[0] == "NO"


def test_listing_price_is_integer_cents(conn: psycopg.Connection) -> None:
    row = conn.execute(
        """
        SELECT data_type FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'lst_listings' AND column_name = 'price'
        """
    ).fetchone()
    assert row[0] == "bigint"


def test_listing_status_is_seven_valued(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _listing(conn, store_id, product_id, "unknown")
    conn.rollback()
    store_id = _store(conn)
    for status in LISTING_STATUSES:
        _listing(conn, store_id, _product(conn), status)


def test_same_store_same_product_is_unique(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    _listing(conn, store_id, product_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _listing(conn, store_id, product_id)
    conn.rollback()
    first_store = _store(conn)
    second_store = _store(conn)
    product_id = _product(conn)
    # 唯一键按店隔离：同一商品可以在另一家店有 Listing。
    _listing(conn, first_store, product_id)
    _listing(conn, second_store, product_id)


def test_versions_are_unique_and_append_only(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    conn.execute(
        "INSERT INTO lst_listing_versions (listing_id, version, payload, changed_by_kind) VALUES (%s, 1, '{}', 'generate')",
        (listing_id,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO lst_listing_versions (listing_id, version, payload, changed_by_kind) VALUES (%s, 1, '{}', 'manual')",
            (listing_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    version_id = conn.execute(
        "INSERT INTO lst_listing_versions (listing_id, version, payload, changed_by_kind) VALUES (%s, 1, '{}', 'generate') RETURNING id",
        (listing_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE lst_listing_versions SET payload = '{\"x\": 1}' WHERE id = %s",
            (version_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    version_id = conn.execute(
        "INSERT INTO lst_listing_versions (listing_id, version, payload, changed_by_kind) VALUES (%s, 1, '{}', 'generate') RETURNING id",
        (listing_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM lst_listing_versions WHERE id = %s", (version_id,))


def test_precheck_is_unique_per_target_version_and_rerun_overwrites(
    conn: psycopg.Connection,
) -> None:
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    conn.execute(
        "INSERT INTO lst_prechecks (target_type, target_id, version, items, passed) VALUES ('listing', %s, 1, '[]', false)",
        (listing_id,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO lst_prechecks (target_type, target_id, version, items, passed) VALUES ('listing', %s, 1, '[]', false)",
            (listing_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    conn.execute(
        "INSERT INTO lst_prechecks (target_type, target_id, version, items, passed) VALUES ('listing', %s, 1, '[]', false)",
        (listing_id,),
    )
    conn.execute(
        """
        INSERT INTO lst_prechecks (target_type, target_id, version, items, passed)
        VALUES ('listing', %s, 1, '[{"no": 1}]', true)
        ON CONFLICT (target_type, target_id, version)
        DO UPDATE SET items = EXCLUDED.items, passed = EXCLUDED.passed
        """,
        (listing_id,),
    )
    items, passed = conn.execute(
        "SELECT items, passed FROM lst_prechecks WHERE target_type = 'listing' AND target_id = %s",
        (listing_id,),
    ).fetchone()
    assert items == [{"no": 1}]
    assert passed is True
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO lst_prechecks (target_type, target_id, version, items) VALUES ('listing', %s, 2, '{}')",
            (listing_id,),
        )


def test_category_map_path_is_unique(conn: psycopg.Connection) -> None:
    conn.execute(
        "INSERT INTO lst_category_maps (internal_path, platform_leaf) VALUES ('家居/收纳', 'leaf-1')"
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO lst_category_maps (internal_path, platform_leaf) VALUES ('家居/收纳', 'leaf-2')"
        )


def test_queue_status_and_interval_are_whitelisted(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    with pytest.raises(psycopg.errors.CheckViolation):
        _queue(conn, store_id, listing_id, "unknown")
    conn.rollback()
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    with pytest.raises(psycopg.errors.CheckViolation):
        _queue(conn, store_id, listing_id, interval_sec=15)
    conn.rollback()
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    for status in QUEUE_STATUSES:
        _queue(conn, store_id, _listing(conn, store_id, _product(conn)), status)


def test_listing_can_be_in_queue_only_once(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    _queue(conn, store_id, listing_id, "queued")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _queue(conn, store_id, listing_id, "uploading")
    conn.rollback()
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    _queue(conn, store_id, listing_id, "failed")
    # 失败/已上架不算「在队」，允许重新入队生成新队列项。
    _queue(conn, store_id, listing_id, "queued")


def test_queue_store_must_match_listing_store(conn: psycopg.Connection) -> None:
    first_store = _store(conn)
    second_store = _store(conn)
    listing_id = _listing(conn, second_store, _product(conn))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        _queue(conn, first_store, listing_id, "queued")


def test_queue_attempts_are_capped(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    listing_id = _listing(conn, store_id, _product(conn))
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO lst_queue_items (store_id, listing_id, seq, status, attempts)
            VALUES (%s, %s, 1, 'queued', 4)
            """,
            (store_id, listing_id),
        )


def test_one_uploading_per_store(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    first = _listing(conn, store_id, _product(conn))
    second = _listing(conn, store_id, _product(conn))
    _queue(conn, store_id, first, "uploading")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _queue(conn, store_id, second, "uploading")


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names
