"""B9 票 06：七个版本位可改、非法位拒绝。"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.platform.application import service
from app.domains.platform.domain import rules


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def test_seven_slots_and_update(conn: psycopg.Connection) -> None:
    data = service.versions(conn)
    assert {item["slot"] for item in data["items"]} == set(rules.VERSION_SLOTS)
    updated = service.save_versions(conn, {"versions": {"api": "2.0.0"}})
    api = next(item for item in updated["items"] if item["slot"] == "api")
    assert api["version"] == "2.0.0"
    assert len(updated["items"]) == 7


def test_illegal_slot_is_rejected_without_change(conn: psycopg.Connection) -> None:
    before = service.versions(conn)
    with pytest.raises(rules.PlatformError):
        service.save_versions(conn, {"versions": {"unknown": "1.0.0"}})
    after = service.versions(conn)
    assert before["items"] == after["items"]


def test_empty_version_is_rejected(conn: psycopg.Connection) -> None:
    with pytest.raises(service.PlatformBadRequest):
        service.save_versions(conn, {"versions": {"api": "  "}})
