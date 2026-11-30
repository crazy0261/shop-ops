"""B2 票 01：四张 prc_ 表、库层约束与索引。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings

# 教程 02 附录 A：字段白名单，多一列少一列都不许。
APPENDIX_A_COLUMNS = {
    "prc_cost_cards": {
        "id", "product_id", "store_id", "purchase", "first_leg", "last_leg",
        "commission", "ads", "return_loss", "billable_weight", "landed_cost",
        "breakeven", "weight_basis", "updated_at",
    },
    "prc_market_inputs": {
        "id", "product_id", "market_price", "category_fee_rate",
        "same_sku_supply", "price_band", "review_barrier", "visual_score",
        "scene_count", "pain_keywords", "source", "updated_at",
    },
    "prc_runs": {
        "id", "workspace_id", "fingerprint", "weights", "product_count",
        "missing_count", "has_demo", "created_at",
    },
    "prc_decisions": {
        "id", "run_id", "product_id", "margin_score", "compete_score",
        "content_score", "total_score", "verdict", "hard_gate_hit",
        "capped_reason", "detail",
    },
}

# 金额列：numeric(12,2)，不用整数分。
MONEY_COLUMNS = {
    "prc_cost_cards": {
        "purchase", "first_leg", "last_leg", "commission", "ads",
        "return_loss", "landed_cost", "breakeven",
    },
    "prc_market_inputs": {"market_price"},
}

EXPECTED_INDEXES = {
    "ux_prc_cost_cards_product_store",
    "ix_prc_cost_cards_store",
    "ux_prc_market_inputs_product",
    "ux_prc_runs_identity",
    "ux_prc_decisions_run_product",
    "ix_prc_decisions_run_total",
    "ix_prc_decisions_run_verdict",
    "ix_prc_decisions_product_run",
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
        "INSERT INTO prd_products (title) VALUES ('定价商品') RETURNING id"
    ).fetchone()[0]


def _store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "B2" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('定价店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def _cost_card(
    conn: psycopg.Connection,
    product_id: uuid.UUID,
    store_id: uuid.UUID | None = None,
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO prc_cost_cards (product_id, store_id, purchase)
        VALUES (%s, %s, 12.34)
        RETURNING id
        """,
        (product_id, store_id),
    ).fetchone()[0]


def _run(conn: psycopg.Connection, fingerprint: str | None = None) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO prc_runs (fingerprint, weights)
        VALUES (%s, '{"margin": 45, "compete": 30, "content": 25}'::jsonb)
        RETURNING id
        """,
        (fingerprint or uuid.uuid4().hex,),
    ).fetchone()[0]


def _decision(
    conn: psycopg.Connection,
    run_id: uuid.UUID,
    product_id: uuid.UUID,
    verdict: str = "worth",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO prc_decisions (run_id, product_id, verdict)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (run_id, product_id, verdict),
    ).fetchone()[0]


def test_four_tables_exist(conn: psycopg.Connection) -> None:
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


def test_money_columns_are_numeric_12_2(conn: psycopg.Connection) -> None:
    for table, columns in MONEY_COLUMNS.items():
        rows = conn.execute(
            """
            SELECT column_name, data_type, numeric_precision, numeric_scale
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s AND column_name = ANY(%s)
            """,
            (table, list(columns)),
        ).fetchall()
        assert {row[0] for row in rows} == columns
        for column, data_type, precision, scale in rows:
            assert (data_type, precision, scale) == ("numeric", 12, 2), (table, column)


def test_default_cost_card_is_unique(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    _cost_card(conn, product_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _cost_card(conn, product_id)


def test_landed_cost_is_generated(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.GeneratedAlways):
        conn.execute(
            "INSERT INTO prc_cost_cards (product_id, purchase, landed_cost) VALUES (%s, 10, 10)",
            (product_id,),
        )


def test_store_override_card_is_allowed(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    store_id = _store(conn)
    _cost_card(conn, product_id)
    _cost_card(conn, product_id, store_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _cost_card(conn, product_id, store_id)


def test_market_input_is_unique_per_product(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    conn.execute(
        "INSERT INTO prc_market_inputs (product_id) VALUES (%s)", (product_id,)
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO prc_market_inputs (product_id) VALUES (%s)", (product_id,)
        )


def test_runs_are_unique_by_workspace_and_fingerprint(conn: psycopg.Connection) -> None:
    fingerprint = uuid.uuid4().hex
    _run(conn, fingerprint)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _run(conn, fingerprint)
    # 指纹只在同一工作区内唯一；另一个工作区可以有自己的同输入批次。
    conn.rollback()
    conn.execute(
        """
        INSERT INTO prc_runs (workspace_id, fingerprint, weights)
        VALUES (%s, %s, '{"margin": 45}'::jsonb)
        """,
        (uuid.uuid4(), fingerprint),
    )


def test_decision_is_unique_per_run_and_product(conn: psycopg.Connection) -> None:
    run_id = _run(conn)
    product_id = _product(conn)
    _decision(conn, run_id, product_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _decision(conn, run_id, product_id, "watch")


def test_verdict_is_three_valued_english(conn: psycopg.Connection) -> None:
    run_id = _run(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        _decision(conn, run_id, product_id, "值得做")
    conn.rollback()
    run_id = _run(conn)
    for verdict in ("worth", "watch", "pass"):
        _decision(conn, run_id, _product(conn), verdict)
    # 不出分的行允许 verdict 为空，但仍然没有第四种值。
    conn.execute(
        "INSERT INTO prc_decisions (run_id, product_id) VALUES (%s, %s)",
        (run_id, _product(conn)),
    )


def test_runs_are_read_only(conn: psycopg.Connection) -> None:
    run_id = _run(conn)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE prc_runs SET fingerprint = 'changed' WHERE id = %s", (run_id,)
        )
    conn.rollback()
    run_id = _run(conn)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM prc_runs WHERE id = %s", (run_id,))


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names


def test_decision_index_sorts_unscored_last(conn: psycopg.Connection) -> None:
    definition = conn.execute(
        "SELECT pg_get_indexdef('ix_prc_decisions_run_total'::regclass)"
    ).fetchone()[0]
    assert "NULLS LAST" in definition


def test_decisions_are_read_only(conn: psycopg.Connection) -> None:
    run_id = _run(conn)
    product_id = _product(conn)
    decision_id = _decision(conn, run_id, product_id)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE prc_decisions SET total_score = 99 WHERE id = %s", (decision_id,)
        )
    conn.rollback()
    run_id = _run(conn)
    decision_id = _decision(conn, run_id, _product(conn))
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM prc_decisions WHERE id = %s", (decision_id,))


def test_market_input_ranges_are_enforced(conn: psycopg.Connection) -> None:
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO prc_market_inputs (product_id, category_fee_rate) VALUES (%s, -0.5)",
            (product_id,),
        )
    conn.rollback()
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO prc_market_inputs (product_id, category_fee_rate) VALUES (%s, 1.0)",
            (product_id,),
        )
    conn.rollback()
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO prc_cost_cards (product_id, purchase) VALUES (%s, -1)",
            (product_id,),
        )


def test_scored_decision_requires_verdict(conn: psycopg.Connection) -> None:
    run_id = _run(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO prc_decisions (run_id, product_id, total_score) VALUES (%s, %s, 82)",
            (run_id, product_id),
        )


def test_verdict_constraint_has_documented_name(conn: psycopg.Connection) -> None:
    names = {
        row[0]
        for row in conn.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'prc_decisions'::regclass"
        ).fetchall()
    }
    assert "prc_decisions_verdict_check" in names
