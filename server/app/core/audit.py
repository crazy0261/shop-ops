"""B6C 审计写入：只记谁、何时、对象、字段摘要，绝不记值。"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from typing import Any

import psycopg

DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _row_id(row: Any) -> uuid.UUID:
    if isinstance(row, Mapping):
        return row["id"]
    return row[0]


def field_digest(fields: Mapping) -> str:
    """把字段名、类型与值一起做摘要；值本身不落库。"""
    canonical = json.dumps(
        sorted(
            [str(key), type(value).__name__, repr(value)]
            for key, value in fields.items()
        ),
        ensure_ascii=False,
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
) -> uuid.UUID:
    """在调用方事务内写一条审计；摘要只能由字段计算，不接受外部原值。"""
    actor_kind = actor_kind.strip()
    action = action.strip()
    object_type = object_type.strip()
    if not actor_kind or not action or not object_type:
        raise ValueError("审计的 actor/action/object_type 不能为空")
    if fields is not None and not isinstance(fields, Mapping):
        raise ValueError("审计 fields 必须是对象（Mapping）")
    digest = field_digest(fields or {})
    # fullmatch 防止尾部换行绕过（`$` 会匹配 \n 之前）。
    if DIGEST_PATTERN.fullmatch(digest) is None:
        raise ValueError("审计字段摘要必须是 64 位十六进制")
    row = conn.execute(
        """
        INSERT INTO core_audits
            (actor_kind, action, object_type, object_id, field_digest)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (actor_kind, action, object_type, object_id, digest),
    ).fetchone()
    return _row_id(row)
