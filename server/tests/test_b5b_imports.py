"""B5B 票 02：指标导入（列映射 / 缺列 / 幂等 / 聚合）。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.insight.application import service
from tests import b5b_support as support

MAPPING = {
    "product_id": "商品",
    "stat_date": "日期",
    "gmv": "销售额",
    "orders": "单量",
    "visitors": "访客",
    "ad_spend": "广告费",
    "ad_gmv": "归因GMV",
}


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    support.clean(connection)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _row(product, **overrides) -> dict:
    body = {
        "商品": str(product),
        "日期": "2026-11-30",
        "销售额": "100.00",
        "单量": "2",
        "访客": "50",
        "广告费": "5.00",
        "归因GMV": "30.00",
    }
    body.update(overrides)
    return body


def _import(conn, store, rows, mapping=None):
    return service.import_metrics(
        conn,
        store_id=store,
        body={"filename": "m.json", "mapping": mapping or MAPPING, "rows": rows},
    )


def test_reordered_columns_are_mapped(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    product = support.make_product(conn)
    # 打乱列顺序不影响结果。
    row = {
        "广告费": "5.00",
        "日期": "2026-11-30",
        "访客": "50",
        "商品": str(product),
        "销售额": "100.00",
        "归因GMV": "30.00",
        "单量": "2",
    }
    result = _import(conn, store, [row])
    assert result["rows"] == 1
    assert result["missing_columns"] == []
    data = service.metrics(conn, store_id=store)
    item = data["items"][0]
    assert item["gmv"] == "100.00"
    assert item["orders"] == 2
    assert item["visitors"] == 50


def test_missing_column_is_reported_not_silent(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    product = support.make_product(conn)
    mapping = {key: value for key, value in MAPPING.items() if key != "visitors"}
    result = _import(conn, store, [_row(product)], mapping)
    assert "visitors" in result["missing_columns"]
    item = service.metrics(conn, store_id=store)["items"][0]
    assert item["visitors"] is None


def test_reimport_updates_same_product_day(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    product = support.make_product(conn)
    _import(conn, store, [_row(product)])
    result = _import(conn, store, [_row(product, 销售额="120.00")])
    assert result["rows"] == 1
    rows = service.metrics(conn, store_id=store)["items"]
    assert len(rows) == 1
    assert rows[0]["gmv"] == "120.00"
    assert conn.execute("SELECT count(*) FROM ins_metrics").fetchone()[0] == 1


def test_multiple_rows_aggregate_per_product_day(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    product = support.make_product(conn)
    _import(
        conn,
        store,
        [
            _row(product, 销售额="10.00", 单量="1"),
            _row(product, 销售额="20.00", 单量="3"),
        ],
    )
    item = service.metrics(conn, store_id=store)["items"][0]
    assert item["gmv"] == "30.00"
    assert item["orders"] == 4


def test_bad_rows_are_skipped_with_reason(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    product = support.make_product(conn)
    result = _import(
        conn,
        store,
        [_row(product), _row("not-a-uuid"), _row(product, 日期="2026-13-01")],
    )
    assert result["rows"] == 1
    assert len(result["skipped"]) == 2
    assert all(item["reason"] for item in result["skipped"])


def test_mapping_without_product_column_is_rejected(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    with pytest.raises(service.InsightBadRequest):
        _import(conn, store, [_row(uuid.uuid4())], {"stat_date": "日期"})
