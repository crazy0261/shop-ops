"""B5A 接口层：成本卡、导入、对账、汇率、利润表与导出。"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import load_settings
from tests import b5a_support as support


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(create_app(), raise_server_exceptions=False) as test_client:
        yield test_client


def _setup(conn):
    store = support.make_store(conn)
    product = support.make_product(conn)
    conn.commit()
    return store, product


def test_full_finance_flow(client: TestClient, conn: psycopg.Connection) -> None:
    store, product = _setup(conn)

    card = client.put(
        f"/api/v1/finance/cost-cards/{product}",
        json={
            "store_id": str(store),
            "effective_date": "2026-11-01",
            "purchase": "25.00",
            "first_leg": "5.00",
            "packing": "5.00",
            "source": "batch-2",
        },
    )
    assert card.status_code == 200, card.text
    assert card.json()["card"]["landed_cost"] == "35.00"

    imported = client.post(
        "/api/v1/finance/settlements/import",
        json={
            "store_id": str(store),
            "platform_no": "S-001",
            "period_start": "2026-11-01",
            "period_end": "2026-11-30",
            "currency": "USD",
            "lines": [support.line("L1", product_id=product)],
        },
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["created"] is True

    fx = client.put(
        "/api/v1/finance/fx-rates/2026-11-15",
        json={"base_currency": "USD", "quote_currency": "CNY", "rate": "7.20", "source": "manual"},
    )
    assert fx.status_code == 200, fx.text

    support.make_entry(
        conn, store, amount="10.00", occurred_on="2026-11-15", entry_type="ad", source="ad-1"
    )
    support.make_entry(conn, store, amount="90.00", occurred_on="2026-11-15", source="entry-1")
    conn.commit()

    reconciled = client.post(
        "/api/v1/finance/reconcile", json={"store_id": str(store), "period": "2026-11"}
    )
    assert reconciled.status_code == 200, reconciled.text
    run = reconciled.json()
    assert run["matched_count"] == 1
    detail = client.get(
        f"/api/v1/finance/reconcile/{run['run_id']}", params={"store_id": str(store)}
    )
    assert detail.status_code == 200
    assert len(detail.json()["details"]) == 1

    pnl = client.get(
        "/api/v1/finance/pnl", params={"store_id": str(store), "period": "2026-11"}
    )
    assert pnl.status_code == 200, pnl.text
    assert pnl.json()["totals"]["profit_cny"] == "324.00"

    exported = client.get(
        "/api/v1/finance/export",
        params={"store_id": str(store), "kind": "pnl", "period": "2026-11"},
    )
    assert exported.status_code == 200
    assert "W10_" in exported.headers["content-disposition"]
    assert ".csv" in exported.headers["content-disposition"]

    entries = client.get(
        "/api/v1/finance/entries", params={"store_id": str(store), "period": "2026-11"}
    )
    assert entries.status_code == 200
    assert entries.json()["total"] == 2


def test_missing_store_is_404(client: TestClient) -> None:
    response = client.get(
        "/api/v1/finance/cost-cards",
        params={"store_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert response.status_code == 404


def test_bad_period_is_400(client: TestClient, conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    conn.commit()
    response = client.get(
        "/api/v1/finance/pnl", params={"store_id": str(store), "period": "2026-13"}
    )
    assert response.status_code == 400
