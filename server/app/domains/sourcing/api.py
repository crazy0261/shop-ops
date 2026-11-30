"""B1 货盘与档案：18 条接口。"""

from __future__ import annotations

import uuid
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.sourcing.application import service
from app.domains.sourcing.domain import rules
from app.domains.sourcing.domain.states import (
    CANDIDATE_DECISIONS,
    CANDIDATE_LABELS,
    PRODUCT_LABELS,
    PRODUCT_STATUSES,
    PRODUCT_TABS,
)
from app.domains.sourcing.infrastructure import repo
from app.domains.sourcing.infrastructure.ali1688 import (
    AdapterError,
    Ali1688Adapter,
    Ali1688Port,
)

router = APIRouter(prefix="/api/v1", tags=["sourcing"])

READINESS_LABELS = {"ok": "正常", "warning": "警告", "bad": "差", "unknown": "待补"}


def get_adapter() -> Ali1688Port:
    return Ali1688Adapter()


def _uuid(value: str | None, field: str = "id") -> uuid.UUID:
    if not value:
        raise AppError(400, "request.invalid", f"缺少 {field}")
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AppError(400, "request.invalid", f"{field} 不合法") from exc


def _candidate_payload(row) -> dict:
    return {
        "id": str(row["id"]),
        "external_id": row["external_id"],
        "title": row["title"],
        "source_type": row["source_type"],
        "decision": row["decision"],
        "decision_label": CANDIDATE_LABELS.get(row["decision"], row["decision"]),
        "supplier_id": str(row["supplier_id"]) if row["supplier_id"] else None,
        "supplier_name": row["supplier_name"] if "supplier_name" in row else None,
        "raw_payload": row["raw_payload"],
        "updated_at": row["updated_at"].isoformat(),
    }


# ---------- 候选池 ----------


class OfferIn(BaseModel):
    external_id: str | None = None
    title: str
    source_type: str = "manual"
    supplier_id: str | None = None
    decision: str = "to_compare"
    raw_payload: dict = Field(default_factory=dict)


class OfferBatchIn(BaseModel):
    items: list[OfferIn]


class DecisionIn(BaseModel):
    decision: str


@router.get("/sourcing/offers/search")
def search_offers(
    keyword: str = Query(default=""),
    adapter: Ali1688Port = Depends(get_adapter),
) -> dict:
    try:
        items = adapter.search(keyword)
    except AdapterError as exc:
        status = 429 if exc.kind == "rate_limited" else 503
        raise AppError(status, f"adapter.{exc.kind}", exc.message) from exc
    return {
        "items": items,
        "message": None if items else "这次没找到匹配货源",
        "read_only": True,
    }


@router.get("/sourcing/offers/{candidate_id}")
def get_offer(
    candidate_id: str,
    conn: psycopg.Connection = Depends(get_db),
    adapter: Ali1688Port = Depends(get_adapter),
) -> dict:
    row = repo.get_candidate(conn, _uuid(candidate_id, "candidate_id"))
    if row is None:
        raise AppError(404, "not_found", "候选不存在")
    payload = _candidate_payload(row)
    try:
        payload["detail"] = adapter.detail(row["external_id"] or "")
        payload["detail_missing_capabilities"] = []
    except AdapterError as exc:
        payload["detail"] = None
        payload["detail_missing_capabilities"] = [exc.message]
    return payload


@router.post("/sourcing/offers")
def add_offers(body: OfferBatchIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    size_error = rules.check_batch_size(len(body.items))
    if size_error is not None:
        raise AppError(422, "rule.failed", size_error)

    kept, conflicts = rules.dedupe_batch([item.model_dump() for item in body.items])
    results: list[dict] = []
    added = updated = rejected = 0
    for index, item in enumerate(kept):
        reasons = rules.validate_offer(item)
        if reasons:
            rejected += 1
            results.append({"index": index, "ok": False, "reasons": reasons})
            continue
        candidate_id, inserted = repo.upsert_candidate(conn, item)
        if inserted:
            added += 1
        else:
            updated += 1
        results.append({"index": index, "ok": True, "id": str(candidate_id)})
    conn.commit()
    return {
        "items": results,
        "added": added,
        "updated": updated,
        "rejected": rejected,
        "conflicts": conflicts,
    }


@router.patch("/sourcing/offers/{candidate_id}")
def decide_offer(
    candidate_id: str,
    body: DecisionIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if body.decision not in CANDIDATE_DECISIONS:
        raise AppError(400, "request.invalid", "候选状态不合法")
    target_id = _uuid(candidate_id, "candidate_id")
    row = repo.get_candidate(conn, target_id)
    if row is None:
        raise AppError(404, "not_found", "候选不存在")
    if row["decision"] == "converted" and body.decision != "converted":
        raise AppError(409, "state.conflict", "已建档候选不能退回")
    repo.set_candidate_decision(conn, target_id, body.decision)
    conn.commit()
    return {"id": candidate_id, "decision": body.decision, "decision_label": CANDIDATE_LABELS[body.decision]}


class AssetIn(BaseModel):
    file_id: str | None = None
    role: str = "main"
    sort_no: int = 0
    license_note: str
    fingerprint: str


class VariantIn(BaseModel):
    variant_name: str
    merchant_sku: str | None = None
    stock: int = 0
    price_cents: int
    promo_price_cents: int | None = None


class ArchiveIn(BaseModel):
    assets: list[AssetIn] = Field(default_factory=list)
    variants: list[VariantIn] = Field(default_factory=list)


@router.post("/sourcing/offers/{candidate_id}/archive")
def archive_offer(
    candidate_id: str,
    body: ArchiveIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    try:
        result = service.archive_candidate(
            conn,
            _uuid(candidate_id, "candidate_id"),
            assets=[asset.model_dump() for asset in body.assets],
            variants=[variant.model_dump() for variant in body.variants],
        )
    except service.StateConflict as exc:
        conn.rollback()
        raise AppError(409, "state.conflict", str(exc)) from exc
    except psycopg.Error as exc:
        conn.rollback()
        raise AppError(400, "request.invalid", "建档失败，已全部回滚") from exc
    if result is None:
        raise AppError(404, "not_found", "候选不存在")
    conn.commit()
    detail = repo.product_detail(conn, result["product_id"])
    return {"product": detail, "draft_id": result["draft_id"]}


# ---------- 导入 ----------


class ImportRow(BaseModel):
    external_id: str | None = None
    title: str | None = None
    source_type: str = "import"
    product_id: str | None = None
    raw_payload: dict = Field(default_factory=dict)


class ImportPreviewIn(BaseModel):
    filename: str
    rows: list[ImportRow]


class ImportCommitIn(BaseModel):
    override_protected: bool = False


@router.post("/sourcing/imports")
def preview_import(
    body: ImportPreviewIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if not body.rows:
        raise AppError(400, "request.invalid", "导入文件没有数据行")
    result = service.preview_import(
        conn, body.filename, [row.model_dump() for row in body.rows]
    )
    conn.commit()
    return result


@router.post("/sourcing/imports/{batch_id}/commit")
def commit_import(
    batch_id: str,
    body: ImportCommitIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    batch = repo.get_import_batch(conn, _uuid(batch_id, "batch_id"))
    if batch is None:
        raise AppError(404, "not_found", "导入批次不存在")
    try:
        result = service.commit_import(
            conn, batch, override_protected=body.override_protected
        )
    except service.StateConflict as exc:
        conn.rollback()
        raise AppError(409, "state.conflict", str(exc)) from exc
    conn.commit()
    return result


# ---------- 供应商与类目 ----------


@router.get("/sourcing/suppliers")
def list_suppliers(conn: psycopg.Connection = Depends(get_db)) -> dict:
    items = []
    for row in repo.list_suppliers(conn):
        score = rules.supplier_score(
            row["rebuy_rate"],
            row["rating"],
            row["ship_48h"],
            row["dropship"],
            row["cross_border"],
        )
        items.append(
            {
                "id": str(row["id"]),
                "name": row["name"],
                "channel": row["channel"],
                "metrics": {
                    "rebuy_rate": float(row["rebuy_rate"]) if row["rebuy_rate"] is not None else None,
                    "rating": float(row["rating"]) if row["rating"] is not None else None,
                    "ship_48h": row["ship_48h"],
                    "dropship": row["dropship"],
                    "cross_border": row["cross_border"],
                },
                "score": float(score) if score is not None else None,
                "score_status": "待补" if score is None else "已计算",
            }
        )
    return {"items": items}


@router.get("/sourcing/categories")
def list_categories(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return {
        "items": [
            {
                "id": str(row["id"]),
                "platform": row["platform"],
                "path": row["path"],
                "required_fields": row["required_fields"],
            }
            for row in repo.list_categories(conn)
        ]
    }


# ---------- 商品档案 ----------


class ProductCreateIn(BaseModel):
    title: str
    category_id: str | None = None
    origin: str | None = None
    status: str = "draft"
    fields: dict[str, str] = Field(default_factory=dict)


class ProductPatchIn(BaseModel):
    title: str | None = None
    category_id: str | None = None
    origin: str | None = None
    fields: dict[str, str] | None = None


class StatusIn(BaseModel):
    status: str


def _decorate_detail(detail: dict) -> dict:
    detail["status_label"] = PRODUCT_LABELS.get(detail["status"], detail["status"])
    detail["readiness_label"] = READINESS_LABELS.get(detail["readiness"], detail["readiness"])
    detail["completeness_label"] = (
        "待补" if detail["completeness"] is None else f"{detail['completeness']}%"
    )
    return detail


@router.get("/products")
def list_products(
    tab: str = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20),
    q: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if tab not in PRODUCT_TABS:
        raise AppError(400, "request.invalid", f"未知页签：{tab}")
    if page_size not in (20, 50, 100):
        raise AppError(400, "request.invalid", "每页条数只能是 20 / 50 / 100")
    items, total = repo.list_products(
        conn, tab=tab, limit=page_size, offset=(page - 1) * page_size, query=q
    )
    for item in items:
        item["status_label"] = PRODUCT_LABELS.get(item["status"], item["status"])
        item["readiness_label"] = READINESS_LABELS.get(item["readiness"], item["readiness"])
        item["completeness_label"] = (
            "待补" if item["completeness"] is None else f"{item['completeness']}%"
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/products/{product_id}")
def get_product(product_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    detail = repo.product_detail(conn, _uuid(product_id, "product_id"))
    if detail is None:
        raise AppError(404, "not_found", "档案不存在")
    return _decorate_detail(detail)


@router.post("/products")
def create_product(
    body: ProductCreateIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if not body.title.strip():
        raise AppError(400, "request.invalid", "标题不能为空")
    if body.status not in PRODUCT_STATUSES:
        raise AppError(400, "request.invalid", "档案状态不合法")
    category_id = _uuid(body.category_id, "category_id") if body.category_id else None
    if category_id is not None and repo.get_category(conn, category_id) is None:
        raise AppError(404, "not_found", "类目不存在")
    product_id = repo.create_product(
        conn,
        title=body.title,
        category_id=category_id,
        origin=body.origin,
        status=body.status,
    )
    _append_field_evidence(conn, product_id, {"title": body.title, **body.fields})
    conn.commit()
    return _decorate_detail(repo.product_detail(conn, product_id))


@router.patch("/products/{product_id}")
def patch_product(
    product_id: str,
    body: ProductPatchIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target_id = _uuid(product_id, "product_id")
    if repo.get_product(conn, target_id) is None:
        raise AppError(404, "not_found", "档案不存在")
    provided = body.model_dump(exclude_unset=True)
    changes: dict[str, object] = {}
    if "title" in provided:
        if not (body.title or "").strip():
            raise AppError(400, "request.invalid", "标题不能为空")
        changes["title"] = body.title
    if "origin" in provided:
        changes["origin"] = body.origin
    if "category_id" in provided:
        if body.category_id is None:
            changes["category_id"] = None
        else:
            category_id = _uuid(body.category_id, "category_id")
            if repo.get_category(conn, category_id) is None:
                raise AppError(404, "not_found", "类目不存在")
            changes["category_id"] = category_id
    repo.update_product(conn, target_id, changes)
    field_values = dict(body.fields or {})
    if "title" in changes:
        field_values["title"] = str(changes["title"])
    _append_field_evidence(conn, target_id, field_values)
    conn.commit()
    return _decorate_detail(repo.product_detail(conn, target_id))


def _append_field_evidence(conn: psycopg.Connection, product_id, values: dict[str, str]) -> None:
    for key, value in values.items():
        repo.append_evidence(
            conn,
            product_id=product_id,
            field_key=key,
            source_type="manual",
            value_raw=None if value is None else str(value),
            value_path=f"$.{key}",
            confidence=rules.confidence_for("manual"),
            is_missing=value is None or str(value).strip() == "",
        )


@router.patch("/products/{product_id}/status")
def change_status(
    product_id: str,
    body: StatusIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    if body.status not in PRODUCT_STATUSES:
        raise AppError(400, "request.invalid", "档案状态不合法")
    target_id = _uuid(product_id, "product_id")
    if repo.get_product(conn, target_id) is None:
        raise AppError(404, "not_found", "档案不存在")
    repo.set_product_status(conn, target_id, body.status)
    conn.commit()
    return {"id": product_id, "status": body.status, "status_label": PRODUCT_LABELS[body.status]}


@router.get("/products/{product_id}/evidence")
def get_evidence(product_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    detail = repo.product_detail(conn, _uuid(product_id, "product_id"))
    if detail is None:
        raise AppError(404, "not_found", "档案不存在")
    return {"product_id": product_id, "evidence": detail["evidence"]}


class AssetAttachIn(BaseModel):
    file_id: str | None = None
    role: str = "main"
    sort_no: int = 0
    license_note: str
    fingerprint: str


@router.post("/products/{product_id}/assets")
def attach_asset(
    product_id: str,
    body: AssetAttachIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target_id = _uuid(product_id, "product_id")
    if repo.get_product(conn, target_id) is None:
        raise AppError(404, "not_found", "档案不存在")
    if not body.license_note.strip():
        raise AppError(400, "request.invalid", "授权说明必填")
    asset_id, duplicate = repo.attach_asset(
        conn,
        product_id=target_id,
        file_id=_uuid(body.file_id, "file_id") if body.file_id else None,
        role=body.role,
        sort_no=body.sort_no,
        license_note=body.license_note,
        fingerprint=body.fingerprint,
    )
    conn.commit()
    if duplicate:
        return {"deduplicated": True, "message": "已判重"}
    return {"deduplicated": False, "id": str(asset_id)}


@router.get("/products/{product_id}/variants")
def get_variants(product_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target_id = _uuid(product_id, "product_id")
    if repo.get_product(conn, target_id) is None:
        raise AppError(404, "not_found", "档案不存在")
    return {"items": repo.list_variants(conn, target_id)}


class VariantsIn(BaseModel):
    items: list[VariantIn]


@router.put("/products/{product_id}/variants")
def put_variants(
    product_id: str,
    body: VariantsIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target_id = _uuid(product_id, "product_id")
    if repo.get_product(conn, target_id) is None:
        raise AppError(404, "not_found", "档案不存在")
    if rules.variant_limit_exceeded(len(body.items)):
        raise AppError(422, "rule.failed", "最多 20 个变体")
    try:
        repo.replace_variants(conn, target_id, [item.model_dump() for item in body.items])
    except psycopg.Error as exc:
        conn.rollback()
        raise AppError(400, "request.invalid", "变体保存失败，已回滚") from exc
    conn.commit()
    return {"items": repo.list_variants(conn, target_id)}
