"""B6C 票 04：文件指纹去重、流式下载、主密钥自检与读取审计。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import load_settings
from app.core import crypto, files

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


@pytest.fixture()
def conn() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(load_settings().app_db_dsn)
    connection.execute("TRUNCATE core_files CASCADE")
    connection.commit()
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _temp_file(name: str, content: bytes) -> Path:
    DATA.mkdir(exist_ok=True)
    path = DATA / name
    path.write_bytes(content)
    return path


def test_same_file_is_stored_once(conn: psycopg.Connection) -> None:
    path = _temp_file(f"b6c-{uuid.uuid4().hex}.txt", b"same bytes")
    try:
        first = files.store_file(conn, path=path, owner_domain="content")
        second = files.store_file(conn, path=path, owner_domain="content")
        assert first["id"] == second["id"]
        assert first["deduplicated"] is False
        assert second["deduplicated"] is True
        assert conn.execute("SELECT count(*) FROM core_files").fetchone()[0] == 1
    finally:
        path.unlink(missing_ok=True)


def test_different_files_are_separate(conn: psycopg.Connection) -> None:
    one = _temp_file(f"b6c-{uuid.uuid4().hex}.txt", b"one")
    two = _temp_file(f"b6c-{uuid.uuid4().hex}.txt", b"two")
    try:
        files.store_file(conn, path=one, owner_domain="content")
        files.store_file(conn, path=two, owner_domain="content")
        assert conn.execute("SELECT count(*) FROM core_files").fetchone()[0] == 2
    finally:
        one.unlink(missing_ok=True)
        two.unlink(missing_ok=True)


def test_path_traversal_is_rejected() -> None:
    with pytest.raises(PermissionError):
        files.resolve_safe_path("/etc/passwd")


def test_missing_master_key_refuses_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty.env"
    empty.write_text("", encoding="utf-8")
    monkeypatch.delenv("APP_MASTER_KEY", raising=False)
    monkeypatch.setenv("SHOPOPS_ENV_FILE", str(empty))
    with pytest.raises(crypto.CryptoUnavailable):
        files.require_master_key()


def test_register_and_stream_download(conn: psycopg.Connection) -> None:
    path = _temp_file(f"b6c-{uuid.uuid4().hex}.txt", b"stream me")
    try:
        client = TestClient(create_app(), raise_server_exceptions=False)
        registered = client.post(
            "/api/v1/core/files",
            json={"path": str(path.relative_to(ROOT)), "owner_domain": "test"},
        )
        assert registered.status_code == 200, registered.text
        data = registered.json()
        assert data["deduplicated"] is False
        assert "url" not in data  # 不返回直链

        downloaded = client.get(f"/api/v1/core/files/{data['id']}")
        assert downloaded.status_code == 200
        assert downloaded.content == b"stream me"
        assert "attachment" not in downloaded.headers.get("content-disposition", "")
    finally:
        path.unlink(missing_ok=True)
