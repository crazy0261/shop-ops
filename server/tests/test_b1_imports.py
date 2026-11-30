"""B1 票 05：导入预览、部分成功、保护字段（AC-09、AC-11）。"""

from __future__ import annotations

import psycopg
from fastapi.testclient import TestClient

from app.config import load_settings
from tests.b1_support import create_candidate, create_product, digits


def _count_candidates() -> int:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        return conn.execute("SELECT count(*) FROM src_candidates").fetchone()[0]


def _preview(client: TestClient, rows: list[dict]) -> dict:
    response = client.post(
        "/api/v1/sourcing/imports", json={"filename": "offers.csv", "rows": rows}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _commit(client: TestClient, batch_id: str, *, override: bool = False) -> dict:
    response = client.post(
        f"/api/v1/sourcing/imports/{batch_id}/commit",
        json={"override_protected": override},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_preview_does_not_write(api_client: TestClient) -> None:
    before = _count_candidates()
    result = _preview(
        api_client,
        [{"external_id": digits(), "title": "预览货", "source_type": "import"}],
    )
    assert result["batch_id"]
    assert result["preview"]["valid"] == 1
    assert result["mapping"]
    assert _count_candidates() == before


def test_commit_allows_partial_success(api_client: TestClient) -> None:
    existing = create_candidate(api_client, title="旧标题", source_type="import")
    rows = [
        {"external_id": existing["external_id"], "title": "旧标题-导入更新", "source_type": "import"},
        *[
            {"external_id": digits(), "title": f"新货{i}", "source_type": "import"}
            for i in range(8)
        ],
        {"external_id": digits(), "title": "   ", "source_type": "import"},
    ]
    assert len(rows) == 10

    batch = _preview(api_client, rows)
    result = _commit(api_client, batch["batch_id"])
    counts = result["counts"]

    assert counts == {"added": 8, "updated": 1, "skipped": 0, "failed": 1}
    assert sum(counts.values()) == 10
    assert _count_candidates() == 9

    offer = api_client.get(f"/api/v1/sourcing/offers/{existing['id']}").json()
    assert offer["title"] == "旧标题-导入更新"


def test_protected_field_is_skipped_then_overridden(api_client: TestClient) -> None:
    product = create_product(api_client, title="人工标题")

    batch = _preview(
        api_client,
        [{"product_id": product["id"], "title": "导入标题", "source_type": "import"}],
    )
    result = _commit(api_client, batch["batch_id"])
    assert result["counts"]["skipped"] == 1
    assert api_client.get(f"/api/v1/products/{product['id']}").json()["title"] == "人工标题"

    batch = _preview(
        api_client,
        [{"product_id": product["id"], "title": "覆盖标题", "source_type": "import"}],
    )
    result = _commit(api_client, batch["batch_id"], override=True)
    assert result["counts"]["updated"] == 1
    assert api_client.get(f"/api/v1/products/{product['id']}").json()["title"] == "覆盖标题"

    with psycopg.connect(load_settings().app_db_dsn) as conn:
        events = conn.execute(
            "SELECT count(*) FROM core_events WHERE name = 'product.field_overridden'"
        ).fetchone()[0]
    assert events >= 1


def test_committed_batch_cannot_commit_twice(api_client: TestClient) -> None:
    batch = _preview(api_client, [{"external_id": digits(), "title": "一次", "source_type": "import"}])
    _commit(api_client, batch["batch_id"])
    again = api_client.post(
        f"/api/v1/sourcing/imports/{batch['batch_id']}/commit",
        json={"override_protected": False},
    )
    assert again.status_code == 409
