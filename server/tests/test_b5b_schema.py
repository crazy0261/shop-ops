"""B5B 票 01：五张 ins_ 表、指标唯一与日报唯一。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings

APPENDIX_A_COLUMNS = {
    "ins_metric_imports": {
        "id", "store_id", "filename", "mapping_version", "rows",
        "missing_columns", "created_at",
    },
    "ins_metrics": {
        "id", "store_id", "product_id", "stat_date", "gmv", "orders",
        "ad_gmv", "ad_spend", "visitors", "source_row",
    },
    "ins_reports": {
        "id", "store_id", "report_date", "baseline_meta", "status", "created_at",
    },
    "ins_diagnostics": {
        "id", "report_id", "rule_code", "level", "metric", "current_value",
        "baseline_value", "delta", "source_row", "advice",
    },
    "ins_gaps": {
        "id", "store_id", "report_date", "kind", "detail",
    },
}

RULE_CODES = (
    "gmv_drop", "refund_high", "spend_no_orders", "views_drop",
    "metric_missing", "gmv_spike", "no_data",
)
LEVELS = ("high", "medium", "low")
REPORT_STATUSES = ("generated", "recalculated", "no_data")

EXPECTED_INDEXES = {
    "ux_ins_metrics_store_product_date",
    "ix_ins_metrics_store_date_product",
    "ix_ins_metrics_store_product_date_desc",
    "ux_ins_reports_store_date",
    "ix_ins_reports_store_date_desc",
    "ix_ins_diagnostics_report",
    "ux_ins_gaps_store_date_kind",
    "ix_ins_gaps_store_date",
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
    alias = "I" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('洞察店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def _product(conn: psycopg.Connection) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES ('洞察商品') RETURNING id"
    ).fetchone()[0]


def _metric(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    stat_date: str = "2026-11-30",
    gmv: str | None = "100.00",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO ins_metrics (store_id, product_id, stat_date, gmv, orders, source_row)
        VALUES (%s, %s, %s, %s, 3, 'row-1')
        RETURNING id
        """,
        (store_id, product_id, stat_date, gmv),
    ).fetchone()[0]


def _report(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    report_date: str = "2026-11-30",
    status: str = "generated",
    meta: str | None = '{"window_days": 7, "used_days": 5, "products": 8}',
) -> uuid.UUID:
    meta_value = meta if meta is not None else "{}"
    return conn.execute(
        """
        INSERT INTO ins_reports (store_id, report_date, baseline_meta, status)
        VALUES (%s, %s, %s::jsonb, %s)
        RETURNING id
        """,
        (store_id, report_date, meta_value, status),
    ).fetchone()[0]


def _diagnostic(
    conn: psycopg.Connection,
    report_id: uuid.UUID,
    rule_code: str = "gmv_drop",
    level: str = "high",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO ins_diagnostics
            (report_id, rule_code, level, metric, current_value, baseline_value, delta, source_row, advice)
        VALUES (%s, %s, %s, 'gmv', 100, 130, -0.23, 'row-1', '查看转化链路')
        RETURNING id
        """,
        (report_id, rule_code, level),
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


def test_metric_is_unique_per_store_product_date(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    _metric(conn, store_id, product_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _metric(conn, store_id, product_id)
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    _metric(conn, store_id, product_id, "2026-11-29")
    _metric(conn, store_id, product_id, "2026-11-30")


def test_metric_values_may_be_null_but_not_zero_masked(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    _metric(conn, store_id, product_id, gmv=None)
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _metric(conn, store_id, product_id, gmv="-1")


def test_report_is_unique_and_status_is_three_valued(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    _report(conn, store_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _report(conn, store_id)
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _report(conn, store_id, status="unknown")
    conn.rollback()
    store_id = _store(conn)
    for index, status in enumerate(REPORT_STATUSES):
        _report(conn, store_id, report_date=f"2026-11-{28 + index}", status=status)


def test_no_data_report_may_skip_baseline_meta(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _report(conn, store_id, status="generated", meta="{}")
    conn.rollback()
    store_id = _store(conn)
    _report(conn, store_id, status="no_data", meta=None)


def test_diagnostic_rule_codes_and_levels(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    report_id = _report(conn, store_id)
    with pytest.raises(psycopg.errors.CheckViolation):
        _diagnostic(conn, report_id, rule_code="new_rule")
    conn.rollback()
    store_id = _store(conn)
    report_id = _report(conn, store_id)
    with pytest.raises(psycopg.errors.CheckViolation):
        _diagnostic(conn, report_id, level="critical")
    conn.rollback()
    store_id = _store(conn)
    report_id = _report(conn, store_id)
    for index, code in enumerate(RULE_CODES):
        _diagnostic(conn, report_id, rule_code=code, level=LEVELS[index % 3])


def test_gap_is_unique_per_store_date_kind(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    conn.execute(
        "INSERT INTO ins_gaps (store_id, report_date, kind, detail) VALUES (%s, '2026-11-30', 'missing_metric', '广告花费')",
        (store_id,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO ins_gaps (store_id, report_date, kind, detail) VALUES (%s, '2026-11-30', 'missing_metric', '重复')",
            (store_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    conn.execute(
        "INSERT INTO ins_gaps (store_id, report_date, kind, detail) VALUES (%s, '2026-11-30', 'missing_metric', '一')",
        (store_id,),
    )
    conn.execute(
        "INSERT INTO ins_gaps (store_id, report_date, kind, detail) VALUES (%s, '2026-11-30', 'no_baseline', '二')",
        (store_id,),
    )


def test_import_missing_columns_must_be_array(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO ins_metric_imports (store_id, filename, mapping_version, missing_columns) VALUES (%s, 'a.csv', 'v1', '{}')",
            (store_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    conn.execute(
        "INSERT INTO ins_metric_imports (store_id, filename, mapping_version, missing_columns) VALUES (%s, 'a.csv', 'v1', '[\"ad_spend\"]')",
        (store_id,),
    )


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names
