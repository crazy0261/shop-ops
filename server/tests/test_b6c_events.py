"""B6C 票 01：事件与业务同事务、只追加；审计不含值。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.core import audit, events


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "E" + uuid.uuid4().hex[:6]
    return conn.execute(
        "INSERT INTO cfg_stores (name, alias, country) VALUES ('事件店', %s, 'US') RETURNING id",
        (alias,),
    ).fetchone()[0]


def test_event_is_visible_in_same_transaction(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    aggregate_id = uuid.uuid4()
    event_id = events.record(
        conn,
        name="store.updated",
        aggregate_type="store",
        aggregate_id=aggregate_id,
        store_id=store_id,
        payload={"field": "alias"},
    )
    row = conn.execute(
        "SELECT delivery_status, payload FROM core_events WHERE id = %s", (event_id,)
    ).fetchone()
    assert row[0] == "pending"
    assert row[1] == {"field": "alias"}


def test_event_rolls_back_with_business(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    aggregate_id = uuid.uuid4()
    events.record(
        conn,
        name="store.updated",
        aggregate_type="store",
        aggregate_id=aggregate_id,
        store_id=store_id,
    )
    conn.rollback()
    count = conn.execute(
        "SELECT count(*) FROM core_events WHERE aggregate_id = %s", (aggregate_id,)
    ).fetchone()[0]
    assert count == 0


def test_event_is_append_only(conn: psycopg.Connection) -> None:
    event_id = events.record(
        conn,
        name="store.updated",
        aggregate_type="store",
        aggregate_id=uuid.uuid4(),
    )
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE core_events SET name = 'changed' WHERE id = %s", (event_id,))
    conn.rollback()
    event_id = events.record(
        conn,
        name="store.updated",
        aggregate_type="store",
        aggregate_id=uuid.uuid4(),
    )
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM core_events WHERE id = %s", (event_id,))


def test_event_rejects_empty_name(conn: psycopg.Connection) -> None:
    with pytest.raises(ValueError):
        events.record(
            conn,
            name="   ",
            aggregate_type="store",
            aggregate_id=uuid.uuid4(),
        )


def test_event_trims_name_and_rejects_non_mapping_payload(
    conn: psycopg.Connection,
) -> None:
    event_id = events.record(
        conn,
        name="  store.updated  ",
        aggregate_type=" store ",
        aggregate_id=uuid.uuid4(),
    )
    row = conn.execute(
        "SELECT name, aggregate_type FROM core_events WHERE id = %s", (event_id,)
    ).fetchone()
    assert row == ("store.updated", "store")
    with pytest.raises(ValueError):
        events.record(
            conn,
            name="x",
            aggregate_type="y",
            aggregate_id=uuid.uuid4(),
            payload=["a", "b"],
        )
    with pytest.raises(TypeError):
        events.record(
            conn,
            name="x",
            aggregate_type="y",
            aggregate_id=uuid.uuid4(),
            payload={"bad": {1, 2}},
        )


def test_store_with_events_can_still_be_deleted(conn: psycopg.Connection) -> None:
    store_id = _store(conn)
    aggregate_id = uuid.uuid4()
    events.record(
        conn,
        name="store.created",
        aggregate_type="store",
        aggregate_id=aggregate_id,
        store_id=store_id,
    )
    conn.execute("DELETE FROM cfg_stores WHERE id = %s", (store_id,))
    assert (
        conn.execute(
            "SELECT count(*) FROM core_events WHERE aggregate_id = %s", (aggregate_id,)
        ).fetchone()[0]
        == 1
    )


def test_event_works_with_dict_row_connection() -> None:
    from psycopg.rows import dict_row

    connection = psycopg.connect(load_settings().app_db_dsn, row_factory=dict_row)
    try:
        event_id = events.record(
            connection,
            name="store.updated",
            aggregate_type="store",
            aggregate_id=uuid.uuid4(),
        )
        assert isinstance(event_id, uuid.UUID)
        audit_id = audit.record(
            connection,
            actor_kind="admin",
            action="store.update",
            object_type="store",
            fields={"alias": "A"},
        )
        assert isinstance(audit_id, uuid.UUID)
    finally:
        connection.rollback()
        connection.close()


def test_audit_stores_digest_not_values(conn: psycopg.Connection) -> None:
    object_id = uuid.uuid4()
    audit_id = audit.record(
        conn,
        actor_kind="admin",
        action="credential.read",
        object_type="store_credential",
        object_id=object_id,
        fields={"app_secret": "sk-live-secret", "app_key": "key-123"},
    )
    digest = conn.execute(
        "SELECT field_digest FROM core_audits WHERE id = %s", (audit_id,)
    ).fetchone()[0]
    assert len(digest) == 64
    assert "secret" not in digest
    assert digest == audit.field_digest(
        {"app_secret": "sk-live-secret", "app_key": "key-123"}
    )
    assert digest != audit.field_digest(
        {"app_secret": "different", "app_key": "key-123"}
    )


def test_audit_digest_is_type_sensitive() -> None:
    assert audit.field_digest({"n": 1}) != audit.field_digest({"n": "1"})
    assert audit.field_digest({"a": ["x"]}) != audit.field_digest({"a": "['x']"})


def test_audit_rejects_blank_fields(conn: psycopg.Connection) -> None:
    with pytest.raises(ValueError):
        audit.record(
            conn,
            actor_kind="  ",
            action="",
            object_type=" ",
            fields={"x": "y"},
        )


def test_audit_columns_have_no_value_slot(conn: psycopg.Connection) -> None:
    columns = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'core_audits'"
        ).fetchall()
    }
    assert columns == {
        "id", "actor_kind", "action", "object_type", "object_id",
        "field_digest", "created_at",
    }


def test_audit_is_append_only(conn: psycopg.Connection) -> None:
    audit_id = audit.record(
        conn,
        actor_kind="admin",
        action="store.update",
        object_type="store",
        fields={"alias": "A"},
    )
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE core_audits SET action = 'changed' WHERE id = %s", (audit_id,))
    conn.rollback()
    audit_id = audit.record(
        conn,
        actor_kind="admin",
        action="store.update",
        object_type="store",
        fields={"alias": "A"},
    )
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM core_audits WHERE id = %s", (audit_id,))
