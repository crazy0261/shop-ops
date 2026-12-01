"""B3 票 06 证据：AC-01~AC-07（采集幂等、边界、版权、三重去重、降级、配额、封面）。"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.content.application import service
from app.domains.content.domain import rules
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


def _sample(external_id: str, **overrides) -> dict:
    payload = {
        "external_id": external_id,
        "author": "作者A",
        "title": "样本",
        "fingerprint": "00000000000000ff",
        "duration_sec": "30",
        "metrics": {"likes": 10, "views": 100},
        "template": "模板A",
        "cover": {"official": True, "url": "https://example.com/cover.jpg"},
    }
    payload.update(overrides)
    return payload


def _collect(conn, samples, *, channel="tiktok", targets="kw", per_target=None, min_likes=None,
             copyright="unknown", note=None, connected=True):
    return service.collect_samples(
        conn,
        channel=channel,
        targets=targets,
        per_target=per_target,
        min_likes=min_likes,
        connected=connected,
        copyright=copyright,
        copyright_note=note,
        samples=samples,
    )


# AC-01 采集幂等 ------------------------------------------------------------
def test_collect_twice_keeps_sample_count(conn: psycopg.Connection) -> None:
    samples = [_sample("v1"), _sample("v2", fingerprint="00000000000000aa")]
    _collect(conn, samples)
    first = conn.execute("SELECT count(*) FROM cnt_samples").fetchone()[0]
    _collect(conn, samples)
    second = conn.execute("SELECT count(*) FROM cnt_samples").fetchone()[0]
    assert first == second == 2
    assert conn.execute("SELECT count(*) FROM cnt_batches").fetchone()[0] == 2


# AC-02 表单边界 ------------------------------------------------------------
def test_six_targets_rejected(conn: psycopg.Connection) -> None:
    with pytest.raises(rules.RuleViolation):
        _collect(conn, [_sample("v1")], targets="a\nb\nc\nd\ne\nf")


def test_per_target_201_rejected(conn: psycopg.Connection) -> None:
    with pytest.raises(rules.RuleViolation):
        _collect(conn, [_sample("v1")], per_target=201)


def test_not_connected_cannot_collect(conn: psycopg.Connection) -> None:
    with pytest.raises(service.ContentInvalid):
        _collect(conn, [_sample("v1")], connected=False)


# AC-03 版权备注 ------------------------------------------------------------
def test_own_without_note_is_rejected(conn: psycopg.Connection) -> None:
    with pytest.raises(rules.RuleViolation):
        _collect(conn, [_sample("v1")], copyright="own", note=None)


# AC-04 三重去重 ------------------------------------------------------------
def test_duplicate_needs_all_three_conditions(conn: psycopg.Connection) -> None:
    _collect(conn, [_sample("v1")])
    # 指纹相同、作者相同，但时长差 3 秒 → 保留。
    result = _collect(conn, [_sample("v2", duration_sec="33")])
    assert result["counts"]["kept"] == 2
    assert result["counts"]["duplicate"] == 0

    # 指纹相同、时长相同、作者不同 → 保留。
    result = _collect(conn, [_sample("v3", author="作者B")])
    assert result["counts"]["duplicate"] == 0

    # 三者同时命中 → 判重。
    result = _collect(conn, [_sample("v4")])
    assert result["counts"]["duplicate"] == 1


def test_author_empty_skips_author_condition(conn: psycopg.Connection) -> None:
    _collect(conn, [_sample("v1", author=None)])
    result = _collect(conn, [_sample("v2", author="作者B")])
    assert result["counts"]["duplicate"] == 1


# AC-05 缺指纹 --------------------------------------------------------------
def test_missing_fingerprint_is_degraded(conn: psycopg.Connection) -> None:
    result = _collect(conn, [_sample("v1", fingerprint=None)])
    assert result["counts"]["degraded"] == 1
    assert result["counts"]["duplicate"] == 0
    row = conn.execute("SELECT narrative FROM cnt_samples").fetchone()[0]
    assert row["degraded"] is True


# AC-06 配额 ----------------------------------------------------------------
def test_fourth_same_author_template_is_quota_dropped(conn: psycopg.Connection) -> None:
    samples = [
        _sample("v1", fingerprint="00000000000000ff", metrics={"likes": 10}),
        _sample("v2", fingerprint="00000000000000aa", duration_sec="40", metrics={"likes": 30}),
        _sample("v3", fingerprint="00000000000000bb", duration_sec="50", metrics={"likes": 20}),
        _sample("v4", fingerprint="00000000000000cc", duration_sec="60", metrics={"likes": 5}),
    ]
    result = _collect(conn, samples)
    assert result["counts"]["kept"] == 3
    assert result["counts"]["quota_dropped"] == 1
    # 原件仍在：4 条都在库里，只是第 4 条被标记。
    assert conn.execute("SELECT count(*) FROM cnt_samples").fetchone()[0] == 4


# AC-07 封面三态 ------------------------------------------------------------
def test_cover_three_states_and_no_placeholder(conn: psycopg.Connection) -> None:
    _collect(
        conn,
        [
            _sample("v1", cover={"official": True, "url": "https://example.com/a.jpg"}),
            _sample(
                "v2",
                fingerprint="00000000000000aa",
                duration_sec="40",
                cover={"temporary_frame": True, "url": "https://example.com/frame.jpg"},
            ),
            _sample("v3", fingerprint="00000000000000bb", duration_sec="50", cover=None),
        ],
    )
    listing = service.list_samples(conn, channel="tiktok")
    covers = {item["external_id"]: item["cover"] for item in listing["items"]}
    assert covers["v1"]["state"] == "official"
    assert covers["v2"]["state"] == "temporary"
    assert covers["v2"]["note"] == "非官方封面"
    assert covers["v3"]["state"] == "missing"
    assert covers["v3"]["url"] is None
    assert covers["v3"]["label"] == "缺封面"
