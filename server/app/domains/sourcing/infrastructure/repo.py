"""B1 仓储：候选、档案、证据、素材、变体、导入、供应商、类目。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.domains.sourcing.domain import rules
from app.domains.sourcing.domain.states import PRODUCT_TABS
from app.shared.time import utc_now


# ---------- 类目与供应商 ----------


def list_categories(conn: psycopg.Connection) -> list[Mapping]:
    return conn.execute(
        "SELECT id, platform, path, required_fields FROM src_categories ORDER BY platform, path"
    ).fetchall()


def get_category(conn: psycopg.Connection, category_id: UUID | None) -> Mapping | None:
    if category_id is None:
        return None
    return conn.execute(
        "SELECT id, platform, path, required_fields FROM src_categories WHERE id = %s",
        (category_id,),
    ).fetchone()


def list_suppliers(conn: psycopg.Connection) -> list[Mapping]:
    return conn.execute(
        """
        SELECT id, name, channel, rebuy_rate, rating, ship_48h, dropship, cross_border, score,
               created_at, updated_at
        FROM src_suppliers
        ORDER BY name
        """
    ).fetchall()


# ---------- 候选 ----------


def upsert_candidate(conn: psycopg.Connection, candidate: Mapping) -> tuple[UUID, bool]:
    external_id = rules.normalize_external_id(candidate.get("external_id"))
    payload = Jsonb(dict(candidate.get("raw_payload") or {}))
    if external_id is None:
        row = conn.execute(
            """
            INSERT INTO src_candidates
                (source_type, external_id, title, supplier_id, decision, raw_payload)
            VALUES (%s, NULL, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                candidate["source_type"],
                candidate["title"],
                candidate.get("supplier_id"),
                candidate.get("decision", "to_compare"),
                payload,
            ),
        ).fetchone()
        return row["id"], True

    row = conn.execute(
        """
        INSERT INTO src_candidates
            (source_type, external_id, title, supplier_id, decision, raw_payload)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (workspace_id, source_type, external_id) WHERE external_id IS NOT NULL
        DO UPDATE SET
            title = EXCLUDED.title,
            supplier_id = EXCLUDED.supplier_id,
            raw_payload = EXCLUDED.raw_payload,
            updated_at = clock_timestamp()
        RETURNING id, (xmax = 0) AS inserted
        """,
        (
            candidate["source_type"],
            external_id,
            candidate["title"],
            candidate.get("supplier_id"),
            candidate.get("decision", "to_compare"),
            payload,
        ),
    ).fetchone()
    return row["id"], bool(row["inserted"])


def get_candidate(conn: psycopg.Connection, candidate_id: UUID) -> Mapping | None:
    return conn.execute(
        """
        SELECT c.*, s.name AS supplier_name
        FROM src_candidates c
        LEFT JOIN src_suppliers s ON s.id = c.supplier_id
        WHERE c.id = %s
        """,
        (candidate_id,),
    ).fetchone()


def list_candidates(
    conn: psycopg.Connection,
    *,
    decision: str | None = None,
    limit: int,
    offset: int,
) -> tuple[list[Mapping], int]:
    where = ""
    params: list[object] = []
    if decision:
        where = "WHERE decision = %s"
        params.append(decision)
    total = conn.execute(
        f"SELECT count(*) AS n FROM src_candidates {where}", params
    ).fetchone()["n"]
    rows = conn.execute(
        f"""
        SELECT c.*, s.name AS supplier_name
        FROM src_candidates c
        LEFT JOIN src_suppliers s ON s.id = c.supplier_id
        {where}
        ORDER BY c.updated_at DESC, c.id
        LIMIT %s OFFSET %s
        """,
        [*params, limit, offset],
    ).fetchall()
    return rows, total


def set_candidate_decision(
    conn: psycopg.Connection, candidate_id: UUID, decision: str
) -> Mapping | None:
    row = conn.execute(
        """
        UPDATE src_candidates
        SET decision = %s, updated_at = clock_timestamp()
        WHERE id = %s
        RETURNING id, decision, updated_at
        """,
        (decision, candidate_id),
    ).fetchone()
    return row


# ---------- 档案 ----------


def create_product(
    conn: psycopg.Connection,
    *,
    title: str,
    category_id: UUID | None = None,
    origin: str | None = None,
    status: str = "draft",
) -> UUID:
    row = conn.execute(
        """
        INSERT INTO prd_products (title, status, category_id, origin)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (title, status, category_id, origin),
    ).fetchone()
    return row["id"]


def get_product(conn: psycopg.Connection, product_id: UUID) -> Mapping | None:
    return conn.execute(
        """
        SELECT p.*, c.platform AS category_platform, c.path AS category_path,
               c.required_fields
        FROM prd_products p
        LEFT JOIN src_categories c ON c.id = p.category_id
        WHERE p.id = %s
        """,
        (product_id,),
    ).fetchone()


def update_product(conn: psycopg.Connection, product_id: UUID, changes: Mapping) -> None:
    if not changes:
        return
    columns = ", ".join(f"{key} = %s" for key in changes)
    conn.execute(
        f"UPDATE prd_products SET {columns}, updated_at = clock_timestamp() WHERE id = %s",
        [*changes.values(), product_id],
    )


def set_product_status(conn: psycopg.Connection, product_id: UUID, status: str) -> None:
    conn.execute(
        "UPDATE prd_products SET status = %s, updated_at = clock_timestamp() WHERE id = %s",
        (status, product_id),
    )


def _latest_evidence_rows(
    conn: psycopg.Connection, product_ids: Sequence[UUID]
) -> list[Mapping]:
    if not product_ids:
        return []
    return conn.execute(
        """
        SELECT DISTINCT ON (product_id, field_key)
            id, product_id, field_key, source_type, confidence, value_path, value_raw,
            collected_at, is_missing
        FROM prd_field_evidence
        WHERE product_id = ANY(%s)
        ORDER BY product_id, field_key, collected_at DESC, id DESC
        """,
        (list(product_ids),),
    ).fetchall()


def _values_from_evidence(product: Mapping, evidence: Iterable[Mapping]) -> dict[str, object]:
    values: dict[str, object] = {"title": product["title"]}
    for row in evidence:
        if row["field_key"] == "title":
            continue
        values[row["field_key"]] = None if row["is_missing"] else row["value_raw"]
    return values


def product_summary(product: Mapping, evidence: Iterable[Mapping]) -> dict:
    required = list(product.get("required_fields") or [])
    values = _values_from_evidence(product, evidence)
    result = rules.completeness(required, values)
    ready = rules.readiness(required, values)
    return {
        "id": str(product["id"]),
        "title": product["title"],
        "status": product["status"],
        "origin": product["origin"],
        "category": (
            {"id": str(product["category_id"]), "path": product["category_path"]}
            if product.get("category_id")
            else None
        ),
        "completeness": result.score,
        "missing": result.missing if result.score is not None else None,
        "readiness": ready,
        "needs_attention": rules.attention_needed(product["status"], ready)
        if result.score is not None
        else False,
        "updated_at": product["updated_at"].isoformat(),
    }


def list_products(
    conn: psycopg.Connection,
    *,
    tab: str = "all",
    limit: int,
    offset: int,
    query: str | None = None,
) -> tuple[list[dict], int]:
    where: list[str] = []
    params: list[object] = []
    statuses = PRODUCT_TABS.get(tab)
    if statuses is not None:
        where.append("p.status = ANY(%s)")
        params.append(list(statuses))
    if query:
        where.append("p.title ILIKE %s")
        params.append(f"%{query}%")
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"""
        SELECT p.*, c.platform AS category_platform, c.path AS category_path,
               c.required_fields
        FROM prd_products p
        LEFT JOIN src_categories c ON c.id = p.category_id
        {clause}
        ORDER BY p.updated_at DESC, p.id
        """,
        params,
    ).fetchall()

    summaries = []
    evidence = _latest_evidence_rows(conn, [row["id"] for row in rows])
    by_product: dict[UUID, list[Mapping]] = {}
    for item in evidence:
        by_product.setdefault(item["product_id"], []).append(item)
    for row in rows:
        summary = product_summary(row, by_product.get(row["id"], []))
        if tab == "attention":
            if not (summary["readiness"] in ("warning", "bad") or summary["needs_attention"]):
                continue
        summaries.append(summary)
    total = len(summaries)
    return summaries[offset : offset + limit], total


def product_detail(conn: psycopg.Connection, product_id: UUID) -> dict | None:
    product = get_product(conn, product_id)
    if product is None:
        return None
    evidence = conn.execute(
        """
        SELECT id, product_id, field_key, source_type, confidence, value_path, value_raw,
               collected_at, is_missing
        FROM prd_field_evidence
        WHERE product_id = %s
        ORDER BY field_key, collected_at DESC, id DESC
        """,
        (product_id,),
    ).fetchall()
    latest = _latest_evidence_rows(conn, [product_id])
    summary = product_summary(product, latest)
    grouped: dict[str, list[dict]] = {}
    for row in evidence:
        grouped.setdefault(row["field_key"], []).append(
            {
                "source_type": row["source_type"],
                "confidence": str(row["confidence"]) if row["confidence"] is not None else None,
                "value_path": row["value_path"],
                "value_raw": row["value_raw"],
                "collected_at": row["collected_at"].isoformat(),
                "is_missing": row["is_missing"],
            }
        )
    gaps = []
    if summary["completeness"] is None:
        gaps.append({"field_key": None, "reason": "待补：未选类目或类目无必填模板"})
    else:
        gaps.extend(
            {"field_key": key, "reason": "待补：缺少字段值"} for key in summary["missing"]
        )
    summary.update(
        {
            "evidence": grouped,
            "gaps": gaps,
            "assets": list_assets(conn, product_id),
            "variants": list_variants(conn, product_id),
            "category_required_fields": list(product.get("required_fields") or []),
        }
    )
    return summary


# ---------- 证据 ----------


def append_evidence(
    conn: psycopg.Connection,
    *,
    product_id: UUID,
    field_key: str,
    source_type: str,
    value_raw: str | None,
    value_path: str | None = None,
    confidence: object = None,
    is_missing: bool = False,
    collected_at: datetime | None = None,
) -> UUID:
    row = conn.execute(
        """
        INSERT INTO prd_field_evidence
            (product_id, field_key, source_type, confidence, value_path, value_raw,
             collected_at, is_missing)
        VALUES (%s, %s, %s, %s, %s, %s, COALESCE(%s, now()), %s)
        RETURNING id
        """,
        (
            product_id,
            field_key,
            source_type,
            confidence if confidence is not None else rules.confidence_for(source_type),
            value_path,
            value_raw,
            collected_at,
            is_missing,
        ),
    ).fetchone()
    return row["id"]


def latest_evidence_source(
    conn: psycopg.Connection, product_id: UUID, field_key: str
) -> str | None:
    row = conn.execute(
        """
        SELECT source_type
        FROM prd_field_evidence
        WHERE product_id = %s AND field_key = %s
        ORDER BY collected_at DESC, id DESC
        LIMIT 1
        """,
        (product_id, field_key),
    ).fetchone()
    return row["source_type"] if row else None


# ---------- 素材与变体 ----------


def list_assets(conn: psycopg.Connection, product_id: UUID) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, file_id, role, sort_no, license_note, fingerprint, created_at
        FROM prd_assets WHERE product_id = %s
        ORDER BY sort_no, created_at
        """,
        (product_id,),
    ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "file_id": str(row["file_id"]) if row["file_id"] else None,
            "role": row["role"],
            "sort_no": row["sort_no"],
            "license_note": row["license_note"],
            "fingerprint": row["fingerprint"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows
    ]


def attach_asset(
    conn: psycopg.Connection,
    *,
    product_id: UUID,
    file_id: UUID | None,
    role: str,
    sort_no: int,
    license_note: str,
    fingerprint: str,
) -> tuple[UUID | None, bool]:
    if not license_note.strip():
        raise ValueError("授权说明必填")
    existing = conn.execute(
        "SELECT fingerprint FROM prd_assets WHERE product_id = %s", (product_id,)
    ).fetchall()
    if rules.duplicate_asset([row["fingerprint"] for row in existing], fingerprint):
        return None, True
    row = conn.execute(
        """
        INSERT INTO prd_assets (product_id, file_id, role, sort_no, license_note, fingerprint)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (product_id, file_id, role, sort_no, license_note, fingerprint),
    ).fetchone()
    return row["id"], False


def list_variants(conn: psycopg.Connection, product_id: UUID) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, variant_name, merchant_sku, stock, price_cents, promo_price_cents, created_at
        FROM prd_variants WHERE product_id = %s
        ORDER BY created_at, id
        """,
        (product_id,),
    ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "variant_name": row["variant_name"],
            "merchant_sku": row["merchant_sku"],
            "stock": row["stock"],
            "price_cents": row["price_cents"],
            "promo_price_cents": row["promo_price_cents"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows
    ]


def replace_variants(conn: psycopg.Connection, product_id: UUID, items: Sequence[Mapping]) -> None:
    if rules.variant_limit_exceeded(len(items)):
        raise ValueError("最多 20 个变体")
    conn.execute("DELETE FROM prd_variants WHERE product_id = %s", (product_id,))
    for item in items:
        conn.execute(
            """
            INSERT INTO prd_variants
                (product_id, variant_name, merchant_sku, stock, price_cents, promo_price_cents)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                product_id,
                item["variant_name"],
                item.get("merchant_sku"),
                item.get("stock", 0),
                item["price_cents"],
                item.get("promo_price_cents"),
            ),
        )


# ---------- 导入批次 ----------


def create_import_batch(
    conn: psycopg.Connection,
    *,
    filename: str,
    fingerprint: str,
    rows: Sequence[Mapping],
    counts: Mapping,
) -> UUID:
    payload = dict(counts)
    payload["rows"] = [dict(row) for row in rows]
    row = conn.execute(
        """
        INSERT INTO src_import_batches (filename, fingerprint, status, counts)
        VALUES (%s, %s, 'preview', %s)
        RETURNING id
        """,
        (filename, fingerprint, Jsonb(payload)),
    ).fetchone()
    return row["id"]


def get_import_batch(conn: psycopg.Connection, batch_id: UUID) -> Mapping | None:
    return conn.execute("SELECT * FROM src_import_batches WHERE id = %s", (batch_id,)).fetchone()


def finish_import_batch(conn: psycopg.Connection, batch_id: UUID, counts: Mapping) -> None:
    conn.execute(
        "UPDATE src_import_batches SET status = 'committed', counts = %s WHERE id = %s",
        (Jsonb(dict(counts)), batch_id),
    )


def fingerprint_of(rows: Sequence[Mapping], filename: str) -> str:
    import hashlib

    text = json.dumps({"filename": filename, "rows": [dict(row) for row in rows]}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    return utc_now().isoformat()
