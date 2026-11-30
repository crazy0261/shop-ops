"""B6C 审计写入：只记谁、何时、对象、字段摘要，绝不记值。"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping

import psycopg

DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def field_digest(fields: Mapping) -> str:
    """把字段名与值一起做摘要；值本身不落库。"""
    canonical = json.dumps(
        {str(key): str(value) for key, value in fields.items()},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def record(
    conn: psycopg.Connection,
    *,
    actor_kind: str,
    action: str,
    object_type: str,
    object_id: uuid.UUID | None = None,
    fields: Mapping | None = None,
    digest: str | None = None,
) -> uuid.UUID:
    """在调用方事务内写一条审计；只接受 64 位十六进制摘要。"""
    if fields is not None and digest is not None:
        raise ValueError("fields 与 digest 只能二选一")
    value = digest if digest is not None else field_digest(fields or {})
    if not DIGEST_PATTERN.match(value):
        raise ValueError("审计只接受 64 位十六进制字段摘要，禁止写入原值")
    row = conn.execute(
        """
        INSERT INTO core_audits
            (actor_kind, action, object_type, object_id, field_digest)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (actor_kind, action, object_type, object_id, value),
    ).fetchone()
    return row[0]
