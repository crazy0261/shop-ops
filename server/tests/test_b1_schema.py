"""B1 票 01：八张表、库层约束、索引与模板种子。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from app.config import load_settings

SERVER_ROOT = Path(__file__).resolve().parents[1]

B1_TABLES = {
    "src_suppliers",
    "src_candidates",
    "src_import_batches",
    "src_categories",
    "prd_products",
    "prd_field_evidence",
    "prd_assets",
    "prd_variants",
}

# 教程 01 附录 A：字段白名单，多一列少一列都不许。
APPENDIX_A_COLUMNS = {
    "src_suppliers": {
        "id", "name", "channel", "rebuy_rate", "rating", "ship_48h",
        "dropship", "cross_border", "score", "created_at", "updated_at",
    },
    "src_candidates": {
        "id", "workspace_id", "source_type", "external_id", "title",
        "supplier_id", "decision", "raw_payload", "created_at", "updated_at",
    },
    "src_import_batches": {
        "id", "workspace_id", "filename", "fingerprint", "status", "counts",
        "created_at",
    },
    "src_categories": {"id", "platform", "path", "required_fields", "created_at"},
    "prd_products": {
        "id", "workspace_id", "title", "status", "category_id", "origin",
        "created_at", "updated_at",
    },
    "prd_field_evidence": {
        "id", "product_id", "field_key", "source_type", "confidence",
        "value_path", "value_raw", "collected_at", "is_missing",
    },
    "prd_assets": {
        "id", "product_id", "file_id", "role", "sort_no", "license_note",
        "fingerprint", "created_at",
    },
    "prd_variants": {
        "id", "product_id", "variant_name", "merchant_sku", "stock",
        "price_cents", "promo_price_cents", "created_at",
    },
}

EXPECTED_INDEXES = {
    "ux_src_suppliers_name_lower",
    "ux_src_categories_platform_path",
    "ux_src_candidates_identity",
    "ix_src_candidates_decision_updated",
    "ix_src_import_batches_fingerprint",
    "ix_prd_products_status_updated",
    "ix_prd_products_category",
    "ix_prd_products_title_trgm",
    "ix_prd_field_evidence_lookup",
    "ux_prd_assets_product_fingerprint",
    "ix_prd_variants_product",
}


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _supplier(conn: psycopg.Connection, name: str | None = None) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO src_suppliers (name, channel) VALUES (%s, 'ali1688') RETURNING id",
        (name or ("供应商" + uuid.uuid4().hex[:6]),),
    ).fetchone()[0]


def _candidate(
    conn: psycopg.Connection,
    *,
    external_id: str | None = None,
    decision: str = "to_compare",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO src_candidates (source_type, external_id, title, decision)
        VALUES ('ali1688', %s, '候选商品', %s)
        RETURNING id
        """,
        (external_id if external_id is not None else str(uuid.uuid4().int)[:8], decision),
    ).fetchone()[0]


def _product(conn: psycopg.Connection, status: str = "draft") -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title, status) VALUES ('档案商品', %s) RETURNING id",
        (status,),
    ).fetchone()[0]


def test_eight_tables_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert B1_TABLES <= names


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


def test_category_templates_seeded_and_idempotent(conn: psycopg.Connection) -> None:
    count_before = conn.execute("SELECT count(*) FROM src_categories").fetchone()[0]
    assert count_before == 5

    config = Config(str(SERVER_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(SERVER_ROOT / "migrations"))
    command.upgrade(config, "head")

    with psycopg.connect(load_settings().app_db_dsn) as fresh:
        count_after = fresh.execute("SELECT count(*) FROM src_categories").fetchone()[0]
    assert count_after == 5


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names


def test_candidate_external_id_format(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _candidate(conn, external_id="1234")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        _candidate(conn, external_id="1" * 21)


def test_candidate_decision_is_five_valued(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _candidate(conn, decision="unknown")


def test_candidate_identity_is_unique(conn: psycopg.Connection) -> None:
    supplier_id = _supplier(conn)
    external_id = str(uuid.uuid4().int)[:12]
    _candidate(conn, external_id=external_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            """
            INSERT INTO src_candidates (source_type, external_id, title, supplier_id)
            VALUES ('ali1688', %s, '重复候选', %s)
            """,
            (external_id, supplier_id),
        )


def test_candidates_without_external_id_are_exempt(conn: psycopg.Connection) -> None:
    conn.execute(
        "INSERT INTO src_candidates (source_type, external_id, title) VALUES ('manual', NULL, '手工一')"
    )
    conn.execute(
        "INSERT INTO src_candidates (source_type, external_id, title) VALUES ('manual', NULL, '手工二')"
    )
    count = conn.execute(
        "SELECT count(*) FROM src_candidates WHERE source_type = 'manual' AND external_id IS NULL"
    ).fetchone()[0]
    assert count == 2


def test_product_status_is_seven_valued(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _product(conn, status="unknown")


def test_import_status_is_two_valued(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO src_import_batches (filename, fingerprint, status) VALUES ('a.csv', 'fp', 'unknown')"
        )


def test_supplier_name_is_unique_ignoring_case(conn: psycopg.Connection) -> None:
    _supplier(conn, name="SameSupplier")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _supplier(conn, name="samesupplier")


def test_evidence_is_append_only(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    evidence_id = conn.execute(
        """
        INSERT INTO prd_field_evidence (product_id, field_key, source_type, value_raw)
        VALUES (%s, 'title', 'manual', '旧标题')
        RETURNING id
        """,
        (product_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE prd_field_evidence SET value_raw = '新标题' WHERE id = %s",
            (evidence_id,),
        )
    conn.rollback()
    product_id = _product(conn)
    evidence_id = conn.execute(
        """
        INSERT INTO prd_field_evidence (product_id, field_key, source_type)
        VALUES (%s, 'title', 'manual')
        RETURNING id
        """,
        (product_id,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM prd_field_evidence WHERE id = %s", (evidence_id,))


def test_asset_requires_license_and_dedupes_fingerprint(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO prd_assets (product_id, role, license_note, fingerprint)
            VALUES (%s, 'main', '   ', 'fp-1')
            """,
            (product_id,),
        )
    conn.rollback()
    product_id = _product(conn)
    conn.execute(
        """
        INSERT INTO prd_assets (product_id, role, license_note, fingerprint)
        VALUES (%s, 'main', '供货商授权', 'fp-1')
        """,
        (product_id,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            """
            INSERT INTO prd_assets (product_id, role, license_note, fingerprint)
            VALUES (%s, 'gallery', '供货商授权', 'fp-1')
            """,
            (product_id,),
        )


def test_variant_limit_is_twenty(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    for index in range(20):
        conn.execute(
            """
            INSERT INTO prd_variants (product_id, variant_name, price_cents)
            VALUES (%s, %s, 1000)
            """,
            (product_id, f"变体{index}"),
        )
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            """
            INSERT INTO prd_variants (product_id, variant_name, price_cents)
            VALUES (%s, '第21个', 1000)
            """,
            (product_id,),
        )
