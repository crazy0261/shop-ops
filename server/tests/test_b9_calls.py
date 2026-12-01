"""B9 票 03：调用记录（摘要 + 哈希 + 按店筛选）。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.platform.application import service


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    connection.execute("TRUNCATE plt_model_calls CASCADE")
    connection.commit()
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _store(conn) -> uuid.UUID:
    alias = "M9" + uuid.uuid4().hex[:6].upper()
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('模型店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def test_record_only_has_summary_and_digest(
    conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    monkeypatch.delenv("SHOPOPS_MODEL_KEY", raising=False)
    store = _store(conn)
    prompt = "这是一段很长的提示词" * 40
    result = service.call_model(conn, capability="文本文案", prompt=prompt, store_id=store)
    detail = service.call_detail(conn, uuid.UUID(result["call_id"]))
    assert detail["request_digest"] != prompt
    assert len(detail["request_digest"]) == 64
    assert detail["request_summary"] is not None
    assert len(detail["request_summary"]) <= 200
    assert prompt not in str(detail)
    columns = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'plt_model_calls'"
        ).fetchall()
    }
    assert "prompt" not in columns


def test_list_filters_by_store_and_capability(
    conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    monkeypatch.delenv("SHOPOPS_MODEL_KEY", raising=False)
    store_a = _store(conn)
    store_b = _store(conn)
    service.call_model(conn, capability="文本文案", prompt="a", store_id=store_a)
    service.call_model(conn, capability="图像生成", prompt="b", store_id=store_a)
    service.call_model(conn, capability="文本文案", prompt="c", store_id=store_b)
    service.call_model(conn, capability="文本文案", prompt="d")

    only_a = service.list_calls(conn, store_id=store_a)
    assert only_a["total"] == 2
    assert all(item["store_id"] == str(store_a) for item in only_a["items"])

    by_cap = service.list_calls(conn, capability="图像生成")
    assert by_cap["total"] == 1

    by_status = service.list_calls(conn, status="mock")
    assert by_status["total"] == 4


def test_page_size_is_limited(conn: psycopg.Connection) -> None:
    with pytest.raises(service.PlatformBadRequest):
        service.list_calls(conn, page_size=30)


def test_unknown_call_is_404(conn: psycopg.Connection) -> None:
    with pytest.raises(service.PlatformNotFound):
        service.call_detail(conn, uuid.uuid4())


def test_unregistered_capability_is_rejected(conn: psycopg.Connection) -> None:
    with pytest.raises(service.PlatformBadRequest):
        service.call_model(conn, capability="未注册能力", prompt="x")
