"""B5 票 01：六张 fin_ 表、金额精度与对账只读。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings

APPENDIX_A_COLUMNS = {
    "fin_cost_cards": {
        "id", "store_id", "product_id", "effective_date", "purchase",
        "first_leg", "packing", "landed_cost", "source", "created_at",
    },
    "fin_accounts": {
        "id", "store_id", "currency", "purpose", "masked_no", "status",
    },
    "fin_settlements": {
        "id", "store_id", "platform_no", "period_start", "period_end",
        "currency", "gross", "fee", "refund", "net", "raw",
    },
    "fin_entries": {
        "id", "store_id", "settlement_id", "entry_type", "amount",
        "currency", "occurred_on", "fx_rate_used", "source",
    },
    "fin_reconcile_runs": {
        "id", "store_id", "period", "total_count", "matched_count",
        "diff_counts", "created_at", "details",
    },
    "fin_fx_rates": {
        "id", "base_currency", "quote_currency", "rate_date", "rate", "source",
    },
}

MONEY_COLUMNS = {
    "fin_cost_cards": {"purchase", "first_leg", "packing", "landed_cost"},
    "fin_settlements": {"gross", "fee", "refund", "net"},
    "fin_entries": {"amount"},
}

EXPECTED_INDEXES = {
    "ux_fin_cost_cards_store_product_date",
    "ix_fin_cost_cards_select",
    "ix_fin_entries_store_date",
    "ix_fin_entries_store_type_settlement",
    "ux_fin_entries_store_source",
    "ix_fin_settlements_store_period",
    "ux_fin_settlements_store_no_period",
    "ux_fin_settlements_store_id",
    "ux_fin_fx_rates_pair_date",
    "ix_fin_reconcile_runs_store_created",
}

DIFF_KEYS = ["fee_diff", "no_entry", "amount_mismatch", "date_diff"]


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "F" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('资金店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def _product(conn: psycopg.Connection) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES ('资金商品') RETURNING id"
    ).fetchone()[0]


def _cost_card(
    conn: psycopg.Connection,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    effective_date: str = "2026-11-01",
) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO fin_cost_cards
            (store_id, product_id, effective_date, purchase, first_leg, packing, source)
        VALUES (%s, %s, %s, 10.00, 1.00, 0.50, 'batch-1')
        RETURNING id
        """,
        (store_id, product_id, effective_date),
    ).fetchone()[0]


def test_six_tables_exist(conn: psycopg.Connection) -> None:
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


def test_cost_card_is_unique_per_store_product_date(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    _cost_card(conn, store_id, product_id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        _cost_card(conn, store_id, product_id)
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    _cost_card(conn, store_id, product_id, "2026-11-01")
    _cost_card(conn, store_id, product_id, "2026-11-10")


def test_landed_cost_is_generated(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    product_id = _product(conn)
    card_id = _cost_card(conn, store_id, product_id)
    landed = conn.execute(
        "SELECT landed_cost FROM fin_cost_cards WHERE id = %s", (card_id,)
    ).fetchone()[0]
    assert str(landed) == "11.50"
    conn.rollback()
    store_id = _store(conn)
    product_id = _product(conn)
    with pytest.raises(psycopg.errors.GeneratedAlways):
        conn.execute(
            """
            INSERT INTO fin_cost_cards
                (store_id, product_id, effective_date, purchase, landed_cost, source)
            VALUES (%s, %s, '2026-11-01', 10.00, 0, 'x')
            """,
            (store_id, product_id),
        )


def test_fx_rate_is_unique_per_pair_and_date(conn: psycopg.Connection) -> None:
    conn.execute(
        "INSERT INTO fin_fx_rates (base_currency, quote_currency, rate_date, rate, source) VALUES ('USD', 'CNY', '2026-11-01', 7.2, 'platform')"
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO fin_fx_rates (base_currency, quote_currency, rate_date, rate, source) VALUES ('USD', 'CNY', '2026-11-01', 7.3, 'manual')"
        )
    conn.rollback()
    conn.execute(
        "INSERT INTO fin_fx_rates (base_currency, quote_currency, rate_date, rate, source) VALUES ('USD', 'CNY', '2026-11-01', 7.2, 'platform')"
    )
    conn.execute(
        "INSERT INTO fin_fx_rates (base_currency, quote_currency, rate_date, rate, source) VALUES ('CNY', 'USD', '2026-11-01', 0.14, 'platform')"
    )


def test_settlement_is_unique_and_period_ordered(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    conn.execute(
        """
        INSERT INTO fin_settlements
            (store_id, platform_no, period_start, period_end, currency, gross, fee, refund, net)
        VALUES (%s, 'S-1', '2026-11-01', '2026-11-30', 'USD', 100, 5, 2, 93)
        """,
        (store_id,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            """
            INSERT INTO fin_settlements
                (store_id, platform_no, period_start, period_end, currency, gross, fee, refund, net)
            VALUES (%s, 'S-1', '2026-11-01', '2026-11-30', 'USD', 100, 5, 2, 93)
            """,
            (store_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO fin_settlements
                (store_id, platform_no, period_start, period_end, currency, net)
            VALUES (%s, 'S-2', '2026-11-30', '2026-11-01', 'USD', 0)
            """,
            (store_id,),
        )


def test_entry_is_unique_per_store_and_source(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    conn.execute(
        """
        INSERT INTO fin_entries (store_id, entry_type, amount, currency, occurred_on, source)
        VALUES (%s, 'settlement', 93.00, 'USD', '2026-11-01', 'rcpt-1')
        """,
        (store_id,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            """
            INSERT INTO fin_entries (store_id, entry_type, amount, currency, occurred_on, source)
            VALUES (%s, 'settlement', 93.00, 'USD', '2026-11-01', 'rcpt-1')
            """,
            (store_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO fin_entries
                (store_id, entry_type, amount, currency, occurred_on, fx_rate_used, source)
            VALUES (%s, 'settlement', 93.00, 'USD', '2026-11-01', 0, 'rcpt-zero')
            """,
            (store_id,),
        )


def test_entry_settlement_must_belong_to_same_store(conn: psycopg.Connection) -> None:
    first_store = _store(conn)
    second_store = _store(conn)
    settlement_id = conn.execute(
        """
        INSERT INTO fin_settlements
            (store_id, platform_no, period_start, period_end, currency, net)
        VALUES (%s, 'S-9', '2026-11-01', '2026-11-30', 'USD', 10)
        RETURNING id
        """,
        (second_store,),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute(
            """
            INSERT INTO fin_entries
                (store_id, settlement_id, entry_type, amount, currency, occurred_on, source)
            VALUES (%s, %s, 'settlement', 10.00, 'USD', '2026-11-01', 'rcpt-cross')
            """,
            (first_store, settlement_id),
        )


def test_reconcile_runs_are_read_only_and_need_four_keys(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    payload = "{" + ", ".join(f'"{key}": {index + 1}' for index, key in enumerate(DIFF_KEYS)) + "}"
    run_id = conn.execute(
        """
        INSERT INTO fin_reconcile_runs
            (store_id, period, total_count, matched_count, diff_counts)
        VALUES (%s, '2026-11', 30, 24, %s::jsonb)
        RETURNING id
        """,
        (store_id, payload),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE fin_reconcile_runs SET matched_count = 30 WHERE id = %s", (run_id,))
    conn.rollback()
    store_id = _store(conn)
    run_id = conn.execute(
        """
        INSERT INTO fin_reconcile_runs
            (store_id, period, total_count, matched_count, diff_counts)
        VALUES (%s, '2026-11', 30, 24, %s::jsonb)
        RETURNING id
        """,
        (store_id, payload),
    ).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM fin_reconcile_runs WHERE id = %s", (run_id,))
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO fin_reconcile_runs
                (store_id, period, total_count, matched_count, diff_counts)
            VALUES (%s, '2026-11', 1, 0, '{"fee_diff": 1}')
            """,
            (store_id,),
        )
    conn.rollback()
    store_id = _store(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO fin_reconcile_runs
                (store_id, period, total_count, matched_count, diff_counts)
            VALUES (%s, '2026-11', 1, 0, %s::jsonb)
            """,
            (store_id, '["fee_diff", "no_entry", "amount_mismatch", "date_diff"]'),
        )


def test_expected_indexes_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    ).fetchall()
    names = {row[0] for row in rows}
    assert EXPECTED_INDEXES <= names
