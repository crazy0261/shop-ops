"""B5B 接口层：导入、日报、诊断、缺口与导出。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import load_settings
from tests import b5b_support as support

REPORT = date(2026, 11, 30)
TODAY = date(2026, 12, 1)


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


def test_import_generate_and_export(client: TestClient, conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    product = support.make_product(conn)
    support.make_metric(
        conn, store, product, REPORT, gmv="10.00", orders=2, visitors=100, ad_spend="1.00"
    )
    for offset in range(1, 8):
        support.make_metric(
            conn,
            store,
            product,
            REPORT - timedelta(days=offset),
            gmv="10.00",
            orders=2,
            visitors=100,
            ad_spend="1.00",
        )
    conn.commit()

    imported = client.post(
        "/api/v1/insight/metrics/import",
        json={
            "store_id": str(store),
            "rows": [
                {
                    "product_id": str(product),
                    "stat_date": "2026-11-30",
                    "gmv": "10.00",
                    "orders": 2,
                    "visitors": 100,
                    "ad_spend": "1.00",
                }
            ],
        },
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["rows"] == 1

    generated = client.post(
        f"/api/v1/insight/reports/{REPORT.isoformat()}/generate",
        params={"store_id": str(store)},
    )
    assert generated.status_code == 200, generated.text
    detail = generated.json()
    assert detail["status"] in ("generated", "recalculated")
    assert detail["baseline"]["product_count"] == 1

    reports = client.get("/api/v1/insight/reports", params={"store_id": str(store)})
    assert reports.status_code == 200
    assert reports.json()["total"] == 1

    if detail["diagnostics"]:
        diagnostic_id = detail["diagnostics"][0]["id"]
        trace = client.get(f"/api/v1/insight/diagnostics/{diagnostic_id}/trace")
        assert trace.status_code == 200
        assert "current_rows" in trace.json()

    exported = client.post(
        "/api/v1/insight/export",
        json={"store_id": str(store), "report_date": REPORT.isoformat(), "kind": "report"},
    )
    assert exported.status_code == 200
    assert "W11_" in exported.headers["content-disposition"]


def test_today_generate_is_400(client: TestClient, conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    conn.commit()
    response = client.post(
        f"/api/v1/insight/reports/{date.today().isoformat()}/generate",
        params={"store_id": str(store)},
    )
    assert response.status_code == 400


def test_missing_store_is_404(client: TestClient) -> None:
    response = client.get(
        "/api/v1/insight/reports",
        params={"store_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert response.status_code == 404
