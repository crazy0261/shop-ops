"""B3 票 03：图组链（底图一生一次 / QA / 改图 / 建组 / 交接）。"""

from __future__ import annotations

import uuid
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


def _create(conn, product_id, files, *, copyright="own", note="自有拍摄", reviewer="复核人", store_id=None):
    return service.create_set(
        conn,
        product_id=product_id,
        store_id=store_id,
        copyright=copyright,
        copyright_note=note,
        assets=[support.asset_payload(file_id, reviewer=reviewer) for file_id in files],
    )


# R-14 建组门槛 -------------------------------------------------------------
def test_one_asset_cannot_build_set(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    file_id = support.make_file(conn)
    with pytest.raises(service.ContentInvalid):
        _create(conn, product, [file_id])


def test_qa_missing_one_item_blocks_set(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    assets = [support.asset_payload(file) for file in files]
    assets[1]["qa"] = {**support.QA_OK, "compliance": False}
    with pytest.raises(service.ContentInvalid) as caught:
        service.create_set(
            conn,
            product_id=product,
            store_id=None,
            copyright="own",
            copyright_note="自有",
            assets=assets,
        )
    assert "合规无违禁" in str(caught.value)


def test_qa_requires_reviewer(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    assets = [support.asset_payload(file) for file in files]
    assets[0]["reviewer"] = " "
    with pytest.raises(service.ContentInvalid) as caught:
        service.create_set(
            conn,
            product_id=product,
            store_id=None,
            copyright="own",
            copyright_note="自有",
            assets=assets,
        )
    assert "复核人" in str(caught.value)


def test_copyright_own_needs_note(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    with pytest.raises(rules.RuleViolation):
        _create(conn, product, files, copyright="own", note=None)


def test_two_qa_assets_build_set(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    result = _create(conn, product, files)
    assert result["status"] == "qa"
    assert result["qa_passed_count"] == 2
    assert len(result["assets"]) == 2


# R-10 / R-11 生成 ---------------------------------------------------------
def test_base_fingerprint_can_only_be_used_once(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    created = _create(conn, product, files)
    thread = support.thread_for(conn, product)
    action = {
        "kind": "generate",
        "base_fingerprint": "base-0001",
        "style_thread": thread,
        "ratio": "1:1",
    }
    first = service.add_set_assets(
        conn, set_id=uuid.UUID(created["id"]), version=None, actions=[action]
    )
    assert first["results"][0]["placeholder"] is True
    with pytest.raises(service.ContentConflict) as caught:
        service.add_set_assets(
            conn,
            set_id=uuid.UUID(created["id"]),
            version=None,
            actions=[action],
        )
    assert "底图已用过" in str(caught.value)


def test_stale_thread_cannot_generate(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    created = _create(conn, product, files)
    thread = support.thread_for(conn, product)
    conn.execute("UPDATE prd_products SET title = '档案已更新' WHERE id = %s", (product,))
    with pytest.raises(service.ContentConflict) as caught:
        service.add_set_assets(
            conn,
            set_id=uuid.UUID(created["id"]),
            version=None,
            actions=[{
                "kind": "generate",
                "base_fingerprint": "base-stale",
                "style_thread": thread,
            }],
        )
    assert "stale" in str(caught.value)


def test_generate_requires_thread(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    created = _create(conn, product, files)
    with pytest.raises(service.ContentInvalid):
        service.add_set_assets(
            conn,
            set_id=uuid.UUID(created["id"]),
            version=None,
            actions=[{"kind": "generate", "base_fingerprint": "base-x"}],
        )


# R-15 局部改图 -------------------------------------------------------------
def test_region_over_45_percent_rejected(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    created = _create(conn, product, files)
    third = support.make_file(conn)
    with pytest.raises(service.ContentInvalid) as caught:
        service.add_set_assets(
            conn,
            set_id=uuid.UUID(created["id"]),
            version=None,
            actions=[{
                "kind": "attach",
                "file_id": str(third),
                "qa": dict(support.QA_OK),
                "reviewer": "复核人",
                "region_ratio": 46,
            }],
        )
    assert "45%" in str(caught.value)


def test_placeholder_cannot_be_parent(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    created = _create(conn, product, files)
    placeholder_file = support.make_file(conn)
    # 库层允许写入占位标记，规则层必须拦住它作父图。
    placeholder_asset = conn.execute(
        """
        INSERT INTO cnt_set_assets (set_id, file_id, qa)
        VALUES (%s, %s, '{"placeholder": true}'::jsonb)
        RETURNING id
        """,
        (created["id"], placeholder_file),
    ).fetchone()[0]
    with pytest.raises(service.ContentInvalid) as caught:
        service.add_set_assets(
            conn,
            set_id=uuid.UUID(created["id"]),
            version=None,
            actions=[{
                "kind": "attach",
                "file_id": str(support.make_file(conn)),
                "qa": dict(support.QA_OK),
                "reviewer": "复核人",
                "parent_asset_id": str(placeholder_asset),
            }],
        )
    assert "占位图不能作父图" in str(caught.value)


# R-16 交接 -----------------------------------------------------------------
def test_handoff_creates_one_draft_and_is_idempotent(conn: psycopg.Connection) -> None:
    store = support.make_store(conn)
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    created = _create(conn, product, files, store_id=store)
    account = uuid.uuid4()
    first = service.handoff_set(
        conn, set_id=uuid.UUID(created["id"]), store_id=store, account_id=account
    )
    assert first["already_handed_off"] is False
    assert first["local_status"] == "draft"
    assert first["channel"] == "browser"
    assert first["quota_unchanged"] is True

    second = service.handoff_set(
        conn, set_id=uuid.UUID(created["id"]), store_id=store, account_id=account
    )
    assert second["already_handed_off"] is True
    assert second["plan_id"] == first["plan_id"]

    count = conn.execute(
        "SELECT count(*) FROM pub_plans WHERE source_kind = 'set' AND source_id = %s",
        (created["id"],),
    ).fetchone()[0]
    assert count == 1


def test_handoff_without_store_is_blocked(conn: psycopg.Connection) -> None:
    product = support.make_product(conn)
    files = [support.make_file(conn), support.make_file(conn)]
    created = _create(conn, product, files)
    with pytest.raises(service.ContentInvalid) as caught:
        service.handoff_set(
            conn,
            set_id=uuid.UUID(created["id"]),
            store_id=None,
            account_id=uuid.uuid4(),
        )
    assert "选择店铺" in str(caught.value)
