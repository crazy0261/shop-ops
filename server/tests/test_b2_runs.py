"""B2 票 03：跑批、输入指纹、幂等与批次只读。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.pricing.application import runs
from app.domains.pricing.domain import rules
from app.domains.pricing.infrastructure import repo


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _product(conn: psycopg.Connection, title: str = "定价商品") -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES (%s) RETURNING id", (title,)
    ).fetchone()[0]


def _card(
    conn: psycopg.Connection,
    product_id: uuid.UUID,
    *,
    purchase: str | None = "72",
    first_leg: str = "7.2",
    last_leg: str = "2",
) -> None:
    conn.execute(
        """
        INSERT INTO prc_cost_cards
            (product_id, purchase, first_leg, last_leg, billable_weight)
        VALUES (%s, %s, %s, %s, 1)
        """,
        (product_id, purchase, first_leg, last_leg),
    )


def _market(
    conn: psycopg.Connection,
    product_id: uuid.UUID,
    *,
    market_price: str | None = "30",
    fee: str = "0.06",
) -> None:
    conn.execute(
        """
        INSERT INTO prc_market_inputs
            (product_id, market_price, category_fee_rate, same_sku_supply,
             price_band, review_barrier, visual_score, scene_count, pain_keywords, source)
        VALUES (%s, %s, %s, 0, '1', '1', 100, 10, %s::jsonb, '{"manual": true}'::jsonb)
        """,
        (product_id, market_price, fee, json.dumps(["a"] * 10)),
    )


def _fixture_product(conn: psycopg.Connection, **card_overrides) -> uuid.UUID:
    product_id = _product(conn)
    _card(conn, product_id, **card_overrides)
    _market(conn, product_id)
    return product_id


def test_run_writes_batch_and_decisions_in_one_call(conn: psycopg.Connection) -> None:
    product_id = _fixture_product(conn)
    result = runs.generate_run(conn, fx_rate="7.2")
    assert result["reused"] is False
    assert result["product_count"] == 1
    assert result["missing_count"] == 0

    run = conn.execute(
        "SELECT fingerprint, weights, product_count FROM prc_runs WHERE id = %s",
        (result["run_id"],),
    ).fetchone()
    assert run[0] == result["fingerprint"]
    assert run[1] == {"margin": "45", "compete": "30", "content": "25"}
    decisions = repo.list_decisions(conn, uuid.UUID(result["run_id"]))
    assert len(decisions) == 1
    assert decisions[0]["product_id"] == product_id
    assert decisions[0]["verdict"] == rules.VERDICT_WORTH
    assert decisions[0]["total_score"] > 70


def test_same_input_returns_same_run(conn: psycopg.Connection) -> None:
    _fixture_product(conn)
    first = runs.generate_run(conn, fx_rate="7.2")
    second = runs.generate_run(conn, fx_rate="7.2")
    assert second["reused"] is True
    assert second["run_id"] == first["run_id"]
    assert second["fingerprint"] == first["fingerprint"]
    count = conn.execute(
        "SELECT count(*) FROM prc_runs WHERE workspace_id = %s AND fingerprint = %s",
        (runs.DEFAULT_WORKSPACE, first["fingerprint"]),
    ).fetchone()[0]
    assert count == 1


def test_changed_input_creates_new_run_and_keeps_old(
    conn: psycopg.Connection,
) -> None:
    product_id = _fixture_product(conn)
    first = runs.generate_run(conn, fx_rate="7.2")
    conn.execute(
        "UPDATE prc_market_inputs SET market_price = 35 WHERE product_id = %s",
        (product_id,),
    )
    second = runs.generate_run(conn, fx_rate="7.2")
    assert second["reused"] is False
    assert second["fingerprint"] != first["fingerprint"]
    assert second["run_id"] != first["run_id"]
    old = repo.list_decisions(conn, uuid.UUID(first["run_id"]))
    assert len(old) == 1


def test_missing_purchase_has_no_score(conn: psycopg.Connection) -> None:
    product_id = _fixture_product(conn, purchase=None)
    result = runs.generate_run(conn, fx_rate="7.2")
    assert result["missing_count"] == 1
    decision = repo.list_decisions(conn, uuid.UUID(result["run_id"]))[0]
    assert decision["product_id"] == product_id
    assert decision["total_score"] is None
    assert decision["verdict"] is None
    assert "缺采购价" in decision["detail"]["no_score_reason"]


def test_demo_and_estimate_flags_change_fingerprint_and_cap(
    conn: psycopg.Connection,
) -> None:
    _fixture_product(conn)
    real = runs.generate_run(conn, fx_rate="7.2")
    demo = runs.generate_run(conn, fx_rate="7.2", has_demo=True)
    assert demo["fingerprint"] != real["fingerprint"]
    decision = repo.list_decisions(conn, uuid.UUID(demo["run_id"]))[0]
    assert decision["verdict"] == "watch"
    assert "demo" in (decision["capped_reason"] or "")

    estimate = runs.generate_run(conn, fx_rate="7.2", has_estimate=True)
    assert estimate["fingerprint"] != real["fingerprint"]
    capped = repo.list_decisions(conn, uuid.UUID(estimate["run_id"]))[0]
    assert capped["verdict"] == "watch"
    assert "estimate" in (capped["capped_reason"] or "")


def test_batch_is_read_only(conn: psycopg.Connection) -> None:
    _fixture_product(conn)
    result = runs.generate_run(conn, fx_rate="7.2")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE prc_runs SET fingerprint = 'changed' WHERE id = %s",
            (result["run_id"],),
        )
    conn.rollback()
    _fixture_product(conn)
    result = runs.generate_run(conn, fx_rate="7.2")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE prc_decisions SET total_score = 99 WHERE run_id = %s",
            (result["run_id"],),
        )


def test_single_product_failure_does_not_abort_batch(
    conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fixture_product(conn)
    _fixture_product(conn)
    calls = {"count": 0}

    def flaky(card, market, *, fx_rate, has_demo, has_estimate):  # noqa: ANN001
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("模拟单商品失败")
        return original(
            card,
            market,
            fx_rate=fx_rate,
            has_demo=has_demo,
            has_estimate=has_estimate,
        )

    original = runs._decide
    monkeypatch.setattr(runs, "_decide", flaky)

    result = runs.generate_run(conn, fx_rate="7.2")
    assert result["product_count"] == 2
    assert result["missing_count"] == 1
    decisions = repo.list_decisions(conn, uuid.UUID(result["run_id"]))
    assert len(decisions) == 2
    assert sum(1 for row in decisions if row["total_score"] is None) == 1
