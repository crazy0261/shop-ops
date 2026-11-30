"""B2B 票 04：队列租约、心跳、回收、死信、节奏与沙箱。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.domains.listing.application import queue
from tests.test_b2b_generate import _product, _store, _valid_changes

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


@pytest.fixture()
def store() -> str:
    store_id = _store()
    yield store_id
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        conn.execute(
            "TRUNCATE lst_queue_items, lst_prechecks, lst_listing_versions, lst_listings CASCADE"
        )
        conn.execute("DELETE FROM cfg_stores WHERE id = %s", (store_id,))
        conn.commit()


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _ready_listing(client: TestClient, store: str) -> str:
    product = _product(client)
    listing = client.post(
        "/api/v1/listings", json={"store_id": store, "product_id": product}
    ).json()
    client.patch(
        f"/api/v1/listings/{listing['id']}",
        json={"version": 1, "changes": _valid_changes(listing["payload"])},
    )
    client.post(f"/api/v1/listings/{listing['id']}/precheck")
    ready = client.post(f"/api/v1/listings/{listing['id']}/ready", json={"version": 2})
    assert ready.status_code == 200, ready.text
    submitted = client.post(f"/api/v1/listings/{listing['id']}/submit")
    assert submitted.status_code == 200, submitted.text
    return listing["id"]


def test_claim_is_exclusive_per_store(api_client: TestClient, store: str, conn: psycopg.Connection) -> None:
    _ready_listing(api_client, store)
    first = queue.claim(conn, uuid.UUID(store), now=T0)
    assert first is not None
    conn.commit()
    with psycopg.connect(load_settings().app_db_dsn) as other:
        assert queue.claim(other, uuid.UUID(store), now=T0) is None


def test_heartbeat_extends_lease(api_client: TestClient, store: str, conn: psycopg.Connection) -> None:
    _ready_listing(api_client, store)
    item = queue.claim(conn, uuid.UUID(store), now=T0)
    assert item is not None
    assert queue.heartbeat(conn, item["id"], now=T0 + timedelta(seconds=50))
    assert queue.reclaim(conn, now=T0 + timedelta(seconds=60)) == 0
    assert queue.reclaim(conn, now=T0 + timedelta(seconds=71)) == 1


def test_reclaim_three_times_lands_in_dead_letter(
    api_client: TestClient, store: str, conn: psycopg.Connection
) -> None:
    _ready_listing(api_client, store)
    sid = uuid.UUID(store)

    assert queue.claim(conn, sid, now=T0) is not None
    assert queue.reclaim(conn, now=T0 + timedelta(seconds=61)) == 1
    assert queue.claim(conn, sid, now=T0 + timedelta(seconds=70)) is not None
    assert queue.reclaim(conn, now=T0 + timedelta(seconds=140)) == 1
    assert queue.claim(conn, sid, now=T0 + timedelta(seconds=150)) is not None
    assert queue.reclaim(conn, now=T0 + timedelta(seconds=220)) == 1

    row = conn.execute(
        "SELECT status, attempts FROM lst_queue_items WHERE store_id = %s", (sid,)
    ).fetchone()
    assert row[0] == "failed"
    assert row[1] == 3


def test_sandbox_processing_goes_online_and_paces_next(
    api_client: TestClient, store: str, conn: psycopg.Connection
) -> None:
    listing_id = _ready_listing(api_client, store)
    result = queue.process_one(conn, uuid.UUID(store), now=T0)
    assert result is not None
    assert result["status"] == "listed"
    assert result["sandbox_id"].startswith("SBX-")
    listing = conn.execute(
        "SELECT status, source_snapshot FROM lst_listings WHERE id = %s", (listing_id,)
    ).fetchone()
    assert listing[0] == "online"
    assert listing[1]["simulated"] is True
    # 节奏未到，同店不能再领下一条
    assert queue.claim(conn, uuid.UUID(store), now=T0 + timedelta(seconds=5)) is None


def test_precheck_failure_pauses_and_does_not_retry(
    api_client: TestClient, store: str, conn: psycopg.Connection
) -> None:
    listing_id = _ready_listing(api_client, store)
    conn.execute(
        """
        UPDATE lst_listings
        SET source_snapshot = jsonb_set(source_snapshot, '{images}', '[]'::jsonb)
        WHERE id = %s
        """,
        (listing_id,),
    )
    result = queue.process_one(conn, uuid.UUID(store), now=T0)
    assert result is not None
    assert result["status"] == "needs_work"
    row = conn.execute(
        "SELECT status FROM lst_listings WHERE id = %s", (listing_id,)
    ).fetchone()
    assert row[0] == "paused"
    item = conn.execute(
        "SELECT status FROM lst_queue_items WHERE listing_id = %s", (listing_id,)
    ).fetchone()
    assert item[0] == "needs_work"


def test_restart_interrupts_running_item(
    api_client: TestClient, store: str, conn: psycopg.Connection
) -> None:
    listing_id = _ready_listing(api_client, store)
    assert queue.claim(conn, uuid.UUID(store), now=T0) is not None
    assert queue.restart(conn) == 1
    item = conn.execute(
        "SELECT status, last_error FROM lst_queue_items WHERE listing_id = %s", (listing_id,)
    ).fetchone()
    assert item[0] == "failed"
    assert "重启" in item[1]
    listing = conn.execute(
        "SELECT status FROM lst_listings WHERE id = %s", (listing_id,)
    ).fetchone()
    assert listing[0] == "paused"
