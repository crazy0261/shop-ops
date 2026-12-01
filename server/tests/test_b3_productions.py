"""B3 票 04：视频八段（返工计数与阻断）。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.content.application import service
from tests import b3_support as support


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _production(conn: psycopg.Connection):
    store = support.make_store(conn)
    product = support.make_product(conn)
    created = service.create_production(
        conn,
        store_id=store,
        product_id=product,
        audience="美国 25–34 女性",
        scene="厨房收纳",
        selling_points=["可叠放", "防潮"],
        duration_sec="30",
        ratio="9:16",
    )
    return store, uuid.UUID(created["id"])


def _to_return(conn: psycopg.Connection, production_id: uuid.UUID) -> None:
    service.direction(conn, production_id, direction_value={"id": "d1", "hook": "痛点开场"})
    service.prompt(conn, production_id, text="提示词 v1", reason="首版")
    service.qc(conn, production_id, must_fix=[], confirmed_by="质检员")
    service.generate(conn, production_id, external_link=None, points=0)


def test_new_production_starts_at_direction(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    detail = service.production_detail(conn, production_id)
    assert detail["stage"] == "direction"
    assert detail["rework_count"] == 0


def test_direction_requires_choice(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    with pytest.raises(service.ContentInvalid):
        service.direction(conn, production_id, direction_value={})


def test_qc_requires_clear_must_fix_and_confirmer(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    service.direction(conn, production_id, direction_value={"id": "d1"})
    service.prompt(conn, production_id, text="提示词", reason="首版")
    with pytest.raises(service.ContentInvalid):
        service.qc(conn, production_id, must_fix=["字幕错字"], confirmed_by="质检员")
    with pytest.raises(service.ContentInvalid):
        service.qc(conn, production_id, must_fix=[], confirmed_by=" ")
    service.qc(conn, production_id, must_fix=[], confirmed_by="质检员")
    assert service.production_detail(conn, production_id)["stage"] == "generate"


def test_happy_path_to_publish_and_handoff(conn: psycopg.Connection) -> None:
    store, production_id = _production(conn)
    _to_return(conn, production_id)
    result = service.return_video(
        conn,
        production_id,
        duration_sec="30",
        width=1080,
        height=1920,
        ratio="9:16",
        watermark="none",
    )
    assert result["accepted"] is True
    assert result["stage"] == "diagnose"

    diagnosed = service.diagnose(conn, production_id, passed=True, note="可发")
    assert diagnosed["stage"] == "publish"

    account = uuid.uuid4()
    first = service.handoff_production(
        conn, production_id=production_id, store_id=store, account_id=account
    )
    assert first["already_handed_off"] is False
    assert first["quota_unchanged"] is True
    second = service.handoff_production(
        conn, production_id=production_id, store_id=store, account_id=account
    )
    assert second["already_handed_off"] is True
    count = conn.execute(
        "SELECT count(*) FROM pub_plans WHERE source_kind = 'production' AND source_id = %s",
        (production_id,),
    ).fetchone()[0]
    assert count == 1


def test_return_duration_off_by_three_seconds_is_rejected(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    _to_return(conn, production_id)
    result = service.return_video(
        conn,
        production_id,
        duration_sec="33",
        width=1080,
        height=1920,
        ratio="9:16",
        watermark="none",
    )
    assert result["accepted"] is False
    assert any("时长差" in item for item in result["problems"])
    assert result["stage"] == "generate"
    assert result["rework_count"] == 1


def test_short_edge_539_is_rejected_and_second_rework_blocks(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    _to_return(conn, production_id)
    first = service.return_video(
        conn,
        production_id,
        duration_sec="30",
        width=539,
        height=1080,
        ratio="9:16",
        watermark="none",
    )
    assert first["accepted"] is False
    assert first["blocked"] is False

    service.generate(conn, production_id, external_link=None, points=0)
    second = service.return_video(
        conn,
        production_id,
        duration_sec="30",
        width=539,
        height=1080,
        ratio="9:16",
        watermark="none",
    )
    assert second["accepted"] is False
    assert second["blocked"] is True
    assert second["stage"] == "blocked"
    assert second["rework_count"] == 2
    assert second["blocked_reason"]

    # 阻断是终态：再推进被拒；库层触发器也不许清零。
    with pytest.raises(service.ContentConflict):
        service.generate(conn, production_id, external_link=None, points=0)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(
            "UPDATE cnt_productions SET stage = 'generate', rework_count = 0 WHERE id = %s",
            (production_id,),
        )
    conn.rollback()


def test_unverified_watermark_is_rejected(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    _to_return(conn, production_id)
    result = service.return_video(
        conn,
        production_id,
        duration_sec="30",
        width=1080,
        height=1920,
        ratio="9:16",
        watermark="unverified",
    )
    assert result["accepted"] is False
    assert any("水印未核验" in item for item in result["problems"])


def test_two_failed_diagnoses_block(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    _to_return(conn, production_id)
    service.return_video(
        conn,
        production_id,
        duration_sec="30",
        width=1080,
        height=1920,
        ratio="9:16",
        watermark="none",
    )
    first = service.diagnose(conn, production_id, passed=False, note="节奏不对")
    assert first["stage"] == "generate"
    service.generate(conn, production_id, external_link=None, points=0)
    service.return_video(
        conn,
        production_id,
        duration_sec="30",
        width=1080,
        height=1920,
        ratio="9:16",
        watermark="none",
    )
    second = service.diagnose(conn, production_id, passed=False, note="还是不对")
    assert second["stage"] == "blocked"
    assert second["rework_count"] == 2


def test_trace_has_all_stages(conn: psycopg.Connection) -> None:
    _, production_id = _production(conn)
    _to_return(conn, production_id)
    trace = service.production_trace(conn, production_id)
    names = [item["event"] for item in trace["events"]]
    assert names == [
        "content.production.created",
        "content.production.direction",
        "content.production.prompt",
        "content.production.qc",
        "content.production.generate",
    ]
