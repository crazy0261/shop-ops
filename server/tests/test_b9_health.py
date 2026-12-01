"""B9 票 04：连接器三态与健康五维。"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from app.config import load_settings
from app.domains.platform.application import service


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    connection.execute("TRUNCATE plt_health_snapshots CASCADE")
    connection.execute("DELETE FROM plt_connectors")
    connection.execute(
        "UPDATE cfg_plugins SET config = '{}'::jsonb, last_test_at = NULL, last_test_result = NULL"
    )
    connection.execute("DELETE FROM cfg_credentials WHERE holder_type = 'plugin'")
    connection.execute("DELETE FROM core_tasks")
    connection.commit()
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def test_connector_three_states_are_distinct(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SHOPOPS_MODEL_KEY", raising=False)
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    conn.execute(
        "UPDATE cfg_plugins SET config = '{\"app_key\": \"k\"}'::jsonb WHERE kind = 'ali1688'"
    )
    conn.execute(
        "UPDATE cfg_plugins SET config = '{\"cli_path\": \"/x\"}'::jsonb, "
        "last_test_result = '401 鉴权失败' WHERE kind = 'designkit'"
    )
    conn.commit()
    items = {item["kind"]: item for item in service.connectors(conn)["items"]}
    assert items["ali1688"]["status"] == "configured"
    assert items["daren"]["status"] == "not_configured"
    assert items["designkit"]["status"] == "auth_failed"
    assert items["model"]["status"] == "not_configured"


def test_selftest_reports_raw_error(conn: psycopg.Connection) -> None:
    conn.execute(
        "UPDATE cfg_plugins SET config = '{\"app_key\": \"k\"}'::jsonb WHERE kind = 'ali1688'"
    )
    conn.commit()
    result = service.selftest(conn, "ali1688")
    assert result["ok"] is False
    assert "平台错误原文" in result["message"]
    assert result["status"] == "auth_failed"
    unconfigured = service.selftest(conn, "daren")
    assert unconfigured["status"] == "not_configured"


def test_health_capture_five_dimensions_and_anomaly(conn: psycopg.Connection) -> None:
    captured = service.capture_health(conn)
    assert captured["captured"] == 5
    report = service.health(conn)
    assert len(report["items"]) == 5
    assert {item["dimension"] for item in report["items"]} == {
        "db", "queue", "external", "model", "disk"
    }

    conn.execute("TRUNCATE plt_health_snapshots")
    conn.execute(
        """
        INSERT INTO plt_health_snapshots (dimension, value, detail, captured_at)
        VALUES ('queue', 'backlog', '积压 3 条', now() - interval '10 minutes'),
               ('queue', 'backlog', '积压 3 条', now() - interval '5 minutes'),
               ('queue', 'backlog', '积压 3 条', now())
        """
    )
    conn.commit()
    report = service.health(conn)
    queue = next(item for item in report["items"] if item["dimension"] == "queue")
    assert queue["anomaly"]["value"] == "backlog"
    assert queue["anomaly"]["minutes"] >= 9
    assert queue["anomaly"]["since"] is not None


def test_capture_if_due_is_idempotent(conn: psycopg.Connection) -> None:
    assert service.capture_health_if_due(conn) is True
    conn.commit()
    assert service.capture_health_if_due(conn) is False


def test_health_without_snapshots_is_empty(conn: psycopg.Connection) -> None:
    report = service.health(conn)
    assert report["items"] == []
    assert "不在打开页面时采集" in report["note"]
