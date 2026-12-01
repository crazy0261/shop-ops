"""B6C 文件端口：内容指纹去重、落盘路径登记与流式读取。"""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.config import load_settings

ALLOWED_ROOTS = ("data", "docs")
ROOT = Path(__file__).resolve().parents[3]


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


def fingerprint_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def store_file(
    conn: psycopg.Connection,
    *,
    path: str | os.PathLike,
    owner_domain: str,
    mime: str = "application/octet-stream",
    store_id: uuid.UUID | None = None,
) -> dict:
    """同文件只登记一份（指纹唯一）；不复制第二份。"""
    target = Path(path)
    if not target.is_absolute():
        target = ROOT / target
    if not target.is_file():
        raise FileNotFoundError(f"文件不存在：{target}")
    fingerprint = fingerprint_file(target)
    size_bytes = target.stat().st_size
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO core_files (fingerprint, size_bytes, mime, path, owner_domain, store_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (fingerprint) DO NOTHING
            RETURNING id, path, mime, size_bytes
            """,
            (fingerprint, size_bytes, mime, str(target), owner_domain, store_id),
        )
        row = cur.fetchone()
        deduplicated = row is None
        if row is None:
            cur.execute(
                "SELECT id, path, mime, size_bytes FROM core_files WHERE fingerprint = %s",
                (fingerprint,),
            )
            row = cur.fetchone()
    return {
        "id": str(row["id"]),
        "fingerprint": fingerprint,
        "path": row["path"],
        "mime": row["mime"],
        "size_bytes": row["size_bytes"],
        "deduplicated": deduplicated,
    }


def get_file(conn: psycopg.Connection, file_id: uuid.UUID) -> dict | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM core_files WHERE id = %s", (file_id,))
        row = cur.fetchone()
        return None if row is None else dict(row)


def resolve_safe_path(path: str) -> Path:
    """只允许读项目 data/ 与 docs/ 下的文件，防目录穿越。"""
    root = ROOT
    target = Path(path)
    if not target.is_absolute():
        target = root / target
    resolved = target.resolve()
    for allowed in ALLOWED_ROOTS:
        base = (root / allowed).resolve()
        if resolved == base or base in resolved.parents:
            return resolved
    raise PermissionError("文件不在允许目录（data/ 或 docs/）内")


def iter_file(path: Path, chunk_size: int = 1024 * 256):
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            yield chunk


def require_master_key() -> None:
    from app.core import crypto

    crypto.require_ready()
