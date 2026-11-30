"""B1 用例：建档事务与导入提交（允许部分成功）。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.domains.sourcing.domain import rules
from app.domains.sourcing.infrastructure import repo


class StateConflict(RuntimeError):
    pass


def archive_candidate(
    conn: psycopg.Connection,
    candidate_id: UUID,
    *,
    assets: Sequence[Mapping],
    variants: Sequence[Mapping],
) -> dict | None:
    candidate = repo.get_candidate(conn, candidate_id)
    if candidate is None:
        return None
    if candidate["decision"] == "converted":
        raise StateConflict("候选已建档，不能重复建档")

    product_id = repo.create_product(
        conn,
        title=candidate["title"],
        origin=candidate["source_type"],
    )
    repo.append_evidence(
        conn,
        product_id=product_id,
        field_key="title",
        source_type=candidate["source_type"],
        value_raw=candidate["title"],
        value_path="$.title",
        confidence=rules.confidence_for(candidate["source_type"]),
    )
    for asset in assets:
        repo.attach_asset(
            conn,
            product_id=product_id,
            file_id=_maybe_uuid(asset.get("file_id")),
            role=asset.get("role", "main"),
            sort_no=asset.get("sort_no", 0),
            license_note=asset["license_note"],
            fingerprint=asset["fingerprint"],
        )
    repo.replace_variants(conn, product_id, variants)
    repo.set_candidate_decision(conn, candidate_id, "converted")
    return {"product_id": product_id, "draft_id": None}


def preview_import(conn: psycopg.Connection, filename: str, rows: Sequence[Mapping]) -> dict:
    conflicts: list[dict] = []
    seen: dict[str, int] = {}
    valid = 0
    failed = 0
    failures: list[dict] = []
    for index, row in enumerate(rows):
        external_id = rules.normalize_external_id(row.get("external_id"))
        if external_id is not None:
            if external_id in seen:
                conflicts.append(
                    {"index": index, "external_id": external_id, "kept_index": seen[external_id]}
                )
            seen[external_id] = index
        reasons = _validate_import_row(row)
        if reasons:
            failed += 1
            failures.append({"index": index, "reasons": reasons})
        else:
            valid += 1
    fingerprint = repo.fingerprint_of(rows, filename)
    batch_id = repo.create_import_batch(
        conn,
        filename=filename,
        fingerprint=fingerprint,
        rows=rows,
        counts={"added": 0, "updated": 0, "skipped": 0, "failed": 0},
    )
    return {
        "batch_id": str(batch_id),
        "mapping": sorted({key for row in rows for key in row}),
        "conflicts": conflicts,
        "preview": {"valid": valid, "failed": failed, "failures": failures},
        "fingerprint": fingerprint,
    }


def commit_import(
    conn: psycopg.Connection,
    batch: Mapping,
    *,
    override_protected: bool,
) -> dict:
    if batch["status"] != "preview":
        raise StateConflict("该批次已提交")
    rows = list((batch["counts"] or {}).get("rows") or [])
    counts = {"added": 0, "updated": 0, "skipped": 0, "failed": 0}
    details: list[dict] = []

    for index, row in enumerate(rows):
        reasons = _validate_import_row(row)
        if reasons:
            counts["failed"] += 1
            details.append({"index": index, "result": "failed", "reasons": reasons})
            continue
        try:
            with conn.transaction():  # 行级 SAVEPOINT：一行坏不拖垮整批
                outcome = _commit_row(conn, row, override_protected)
            counts[outcome["result"]] += 1
            details.append({"index": index, **outcome})
        except psycopg.Error as exc:
            counts["failed"] += 1
            details.append(
                {"index": index, "result": "failed", "reasons": [type(exc).__name__]}
            )

    repo.finish_import_batch(conn, batch["id"], counts)
    return {"counts": counts, "details": details}


def _commit_row(
    conn: psycopg.Connection, row: Mapping, override_protected: bool
) -> dict:
    product_id = _maybe_uuid(row.get("product_id"))
    if product_id is not None:
        product = repo.get_product(conn, product_id)
        if product is None:
            return {"result": "failed", "reasons": ["档案不存在"]}
        source_type = repo.latest_evidence_source(conn, product_id, "title")
        if rules.is_protected_source(source_type) and not override_protected:
            return {"result": "skipped", "reasons": ["保护字段：默认不覆盖人工字段"]}
        repo.update_product(conn, product_id, {"title": row["title"]})
        repo.append_evidence(
            conn,
            product_id=product_id,
            field_key="title",
            source_type="import",
            value_raw=row["title"],
            value_path="$.title",
            confidence=rules.confidence_for("other"),
        )
        if override_protected and rules.is_protected_source(source_type):
            conn.execute(
                """
                INSERT INTO core_events (name, aggregate_type, aggregate_id, payload)
                VALUES ('product.field_overridden', 'prd_products', %s, %s)
                """,
                (product_id, Jsonb({"field_key": "title", "source": "import"})),
            )
        return {"result": "updated", "product_id": str(product_id)}

    candidate_id, inserted = repo.upsert_candidate(
        conn,
        {
            "external_id": row.get("external_id"),
            "title": row["title"],
            "source_type": row.get("source_type", "import"),
            "raw_payload": row.get("raw_payload", {}),
        },
    )
    return {
        "result": "added" if inserted else "updated",
        "candidate_id": str(candidate_id),
    }


def _validate_import_row(row: Mapping) -> list[str]:
    reasons: list[str] = []
    if not str(row.get("title") or "").strip():
        reasons.append("标题不能为空")
    external_id = rules.normalize_external_id(row.get("external_id"))
    if external_id is not None and not rules.EXTERNAL_ID_PATTERN.match(external_id):
        reasons.append("外部编号必须是 5–20 位纯数字")
    product_id = row.get("product_id")
    if product_id is not None:
        try:
            uuid.UUID(str(product_id))
        except ValueError:
            reasons.append("product_id 不合法")
    if external_id is None and product_id is None:
        reasons.append("缺少外部编号或 product_id")
    return reasons


def _maybe_uuid(value: object) -> UUID | None:
    if value is None or value == "":
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None
