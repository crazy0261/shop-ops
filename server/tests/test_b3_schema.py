"""B3 票 01：七张 cnt_ 表、库层约束与索引。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings

APPENDIX_A_COLUMNS = {
    "cnt_samples": {
        "id", "channel", "external_id", "author", "title", "fingerprint",
        "duration_sec", "metrics", "metrics_missing", "copyright",
        "copyright_note", "narrative", "collected_at",
    },
    "cnt_batches": {
        "id", "channel", "targets", "per_target", "counts", "created_at",
    },
    "cnt_sets": {
        "id", "product_id", "store_id", "status", "style_thread_id",
        "qa_passed_count", "created_at", "copyright", "copyright_note",
    },
    "cnt_set_assets": {
        "id", "set_id", "file_id", "role", "qa", "parent_asset_id",
        "region_ratio", "created_at",
    },
    "cnt_batches_gen": {
        "id", "product_id", "model", "seed", "params", "status", "created_at",
    },
    "cnt_productions": {
        "id", "store_id", "product_id", "set_id", "stage", "rework_count",
        "blocked_reason", "created_at",
    },
    "cnt_production_events": {
        "id", "production_id", "stage", "event", "detail", "created_at",
    },
}

SET_STATUSES = ("select", "generate", "qa", "handoff", "blocked")
STAGES = ("direction", "prompt", "qc", "generate", "return", "diagnose", "publish", "blocked")

EXPECTED_INDEXES = {
    "ux_cnt_samples_channel_external",
    "ix_cnt_samples_channel_collected",
    "ix_cnt_samples_fingerprint",
    "ix_cnt_samples_author_template",
    "ux_cnt_set_assets_set_file",
    "ix_cnt_set_assets_set",
    "ux_cnt_batches_gen_base",
    "ix_cnt_productions_store_stage",
    "ix_cnt_production_events_production",
}


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _product(conn: psycopg.Connection) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES ('内容商品') RETURNING id"
    ).fetchone()[0]


def _store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "C" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('内容店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def _file(conn: psycopg.Connection) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO core_files (fingerprint, size_bytes, mime, path, owner_domain)
        VALUES (%s, 1, 'image/png', %s, 'content')
        RETURNING id
        """,
        (uuid.uuid4().hex, "/tmp/" + uuid.uuid4().hex),
    ).fetchone()[0]


def _sample(
    conn: psycopg.Connection,
    *,
    channel: str = "ins",
    external_id: str | None = None,
    fingerprint: str | None = "1134",
    narrative: str = '{"template": "t1"}',
    copyright_value: str = "unknown",
    copyright_note: str | None = None,
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO cnt_samples
            (channel, external_id, author, title, fingerprint, duration_sec,
             copyright, copyright_note, narrative)
        VALUES (%s, %s, '作者A', '样本', %s, 30, %s, %s, %s::jsonb)
        RETURNING id
        """,
        (
            channel,
            external_id or uuid.uuid4().hex[:10],
            fingerprint,
            copyright_value,
            copyright_note,
            narrative,
        ),
    ).fetchone()[0]


def _set(conn: psycopg.Connection, product_id: uuid.UUID, status: str = "qa") -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO cnt_sets (product_id, status, qa_passed_count)
        VALUES (%s, %s, 2)
        RETURNING id
        """,
        (product_id, status),
    ).fetchone()[0]


def _asset(conn: psycopg.Connection, set_id: uuid.UUID, file_id: uuid.UUID | None = None) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO cnt_set_assets (set_id, file_id)
        VALUES (%s, %s)
        RETURNING id
        """,
        (set_id, file_id or _file(conn)),
    ).fetchone()[0]


def _gen(
    conn: psycopg.Connection,
    product_id: uuid.UUID,
    base: str | None = "base-1",
) -> uuid.UUID:
    params = "{}" if base is None else f'{{"base_fingerprint": "{base}"}}'
    return conn.execute(
        """
        INSERT INTO cnt_batches_gen (product_id, params, status)
        VALUES (%s, %s::jsonb, 'pending')
        RETURNING id
        """,
        (product_id, params),
    ).fetchone()[0]


def _production(conn: psycopg.Connection, store_id: uuid.UUID, product_id: uuid.UUID, stage: str = "direction") -> uuid.UUID:
    blocked = stage == "blocked"
    return conn.execute(
        """
        INSERT INTO cnt_productions
            (store_id, product_id, stage, rework_count, blocked_reason)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            store_id,
            product_id,
            stage,
            2 if blocked else 0,
            "两次返工仍不过" if blocked else None,
        ),
    ).fetchone()[0]


def test_seven_tables_exist(conn: psycopg.Connection) -> None:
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


def test_sample_is_unique_per_channel_and_external_id(conn: psycopg.Connection) -> None:
    _sample(conn, external_id="ext-1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _sample(conn, external_id="ext-1")
    conn.rollback()
    _sample(conn, channel="ins", external_id="ext-2")
    _sample(conn, channel="tiktok", external_id="ext-2")


def test_copyright_is_four_valued_and_needs_note(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _sample(conn, copyright_value="第五种")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        _sample(conn, copyright_value="own")
    conn.rollback()
    _sample(conn, copyright_value="own", copyright_note="自拍素材")


def test_missing_fingerprint_needs_degraded_mark(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _sample(conn, fingerprint=None, narrative='{"template": "t1"}')
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        _sample(conn, fingerprint="", narrative='{"template": "t1"}')
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        _sample(conn, fingerprint=None, narrative='{"degraded": false}')
    conn.rollback()
    _sample(conn, fingerprint=None, narrative='{"template": "t1", "degraded": true}')


def test_batch_bounds_are_enforced(conn: psycopg.Connection) -> None:
    conn.execute("INSERT INTO cnt_batches (channel) VALUES ('ins')")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO cnt_batches (channel, targets) VALUES ('ins', '[\"a\",\"b\",\"c\",\"d\",\"e\",\"f\"]')"
        )
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO cnt_batches (channel, targets) VALUES ('ins', '{}')")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO cnt_batches (channel, per_target) VALUES ('ins', 201)")
    conn.rollback()
    conn.execute("INSERT INTO cnt_batches (channel, per_target) VALUES ('ins', 200)")


def test_set_status_and_handoff_threshold(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _set(conn, product_id, "unknown")
    conn.rollback()
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO cnt_sets (product_id, status, qa_passed_count) VALUES (%s, 'handoff', 1)",
            (product_id,),
        )
    conn.rollback()
    product_id = _product(conn)
    for status in SET_STATUSES:
        _set(conn, product_id, status)


def test_set_asset_dedupes_and_caps_region(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    set_id = _set(conn, product_id)
    file_id = _file(conn)
    conn.execute(
        "INSERT INTO cnt_set_assets (set_id, file_id, region_ratio) VALUES (%s, %s, 45)",
        (set_id, file_id),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        _asset(conn, set_id, file_id)
    conn.rollback()
    product_id = _product(conn)
    set_id = _set(conn, product_id)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO cnt_set_assets (set_id, file_id, region_ratio) VALUES (%s, %s, 46)",
            (set_id, _file(conn)),
        )


def test_base_image_is_used_once(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    _gen(conn, product_id, "base-1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _gen(conn, product_id, "base-1")
    conn.rollback()
    product_id = _product(conn)
    _gen(conn, product_id, None)
    _gen(conn, product_id, None)


def test_production_stage_and_rework_bounds(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _production(conn, store_id, product_id, "unknown")
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    for stage in STAGES:
        _production(conn, store_id, product_id, stage)
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO cnt_productions (store_id, product_id, stage, rework_count) VALUES (%s, %s, 'generate', 3)",
            (store_id, product_id),
        )
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO cnt_productions (store_id, product_id, stage) VALUES (%s, %s, 'blocked')",
            (store_id, product_id),
        )


def test_production_events_are_append_only(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    production_id = _production(conn, store_id, product_id)
    event_id = conn.execute(
        "INSERT INTO cnt_production_events (production_id, stage, event) VALUES (%s, 'direction', '选择方向') RETURNING id",
        (production_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE cnt_production_events SET event = '改' WHERE id = %s", (event_id,)
        )
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    production_id = _production(conn, store_id, product_id)
    event_id = conn.execute(
        "INSERT INTO cnt_production_events (production_id, stage, event) VALUES (%s, 'direction', '选择方向') RETURNING id",
        (production_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM cnt_production_events WHERE id = %s", (event_id,))


def test_blocked_production_cannot_reset(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    production_id = _production(conn, store_id, product_id, "blocked")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE cnt_productions SET stage = 'direction', rework_count = 0 WHERE id = %s",
            (production_id,),
        )


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names
