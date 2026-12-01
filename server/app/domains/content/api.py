"""B3 内容生产：18 条接口（D4 §7.2）。"""

from __future__ import annotations

import uuid

import psycopg
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.content.application import service
from app.domains.content.domain import rules

router = APIRouter(prefix="/api/v1/content", tags=["content"])


def _uuid(value: str | None, field: str, *, required: bool = True) -> uuid.UUID | None:
    if value is None or value == "":
        if required:
            raise AppError(400, "request.invalid", f"缺少 {field}")
        return None
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise AppError(400, "request.invalid", f"{field} 不合法") from exc


def _guard(call):
    try:
        return call()
    except service.ContentNotFound as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    except service.ContentConflict as exc:
        raise AppError(409, "state.conflict", str(exc)) from exc
    except rules.RuleViolation as exc:
        raise AppError(400, "request.invalid", str(exc)) from exc
    except service.ContentInvalid as exc:
        raise AppError(422, "rule.failed", str(exc)) from exc


class CollectIn(BaseModel):
    channel: str
    targets: str | list[str]
    per_target: int | None = None
    min_likes: int | None = None
    connected: bool = False
    copyright: str = "unknown"
    copyright_note: str | None = None
    samples: list[dict] = Field(default_factory=list)


class DedupeIn(BaseModel):
    channel: str | None = None


class SetCreateIn(BaseModel):
    product_id: str
    store_id: str | None = None
    copyright: str = "unknown"
    copyright_note: str | None = None
    style_thread: dict | None = None
    assets: list[dict] = Field(default_factory=list)


class SetAssetsIn(BaseModel):
    version: int | None = None
    actions: list[dict] = Field(default_factory=list)


class SetHandoffIn(BaseModel):
    store_id: str | None = None
    account_id: str


class ProductionCreateIn(BaseModel):
    store_id: str
    product_id: str
    set_id: str | None = None
    audience: str | None = None
    scene: str | None = None
    selling_points: list[str] = Field(default_factory=list)
    duration_sec: str | float | int | None = None
    ratio: str | None = None


class DirectionIn(BaseModel):
    direction: dict


class PromptIn(BaseModel):
    text: str
    reason: str | None = None


class QcIn(BaseModel):
    must_fix: list[str] = Field(default_factory=list)
    confirmed_by: str | None = None


class GenerateIn(BaseModel):
    external_link: str | None = None
    points: int | None = None


class ReturnIn(BaseModel):
    duration_sec: str | float | int
    width: int
    height: int
    ratio: str
    watermark: str
    file_id: str | None = None


class DiagnoseIn(BaseModel):
    passed: bool
    note: str | None = None


class ProductionHandoffIn(BaseModel):
    store_id: str
    account_id: str


# --------------------------------------------------------------------------
# 样本
# --------------------------------------------------------------------------
@router.get("/samples")
def list_samples(
    channel: str | None = Query(default=None),
    status: str | None = Query(default=None),
    min_likes: int | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(
        lambda: service.list_samples(
            conn, channel=channel, status=status, min_likes=min_likes
        )
    )


@router.post("/samples/collect")
def collect(body: CollectIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(
        lambda: service.collect_samples(
            conn,
            channel=body.channel,
            targets=body.targets,
            per_target=body.per_target,
            min_likes=body.min_likes,
            connected=body.connected,
            copyright=body.copyright,
            copyright_note=body.copyright_note,
            samples=body.samples,
        )
    )
    conn.commit()
    return result


@router.post("/samples/dedupe")
def dedupe(body: DedupeIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(lambda: service.dedupe(conn, channel=body.channel))
    conn.commit()
    return result


@router.get("/samples/{sample_id}")
def get_sample(sample_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(sample_id, "sample_id")
    return _guard(lambda: service.get_sample(conn, target))


class SampleCopyrightIn(BaseModel):
    copyright: str
    copyright_note: str | None = None


@router.post("/samples/{sample_id}/copyright")
def set_sample_copyright(
    sample_id: str, body: SampleCopyrightIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(sample_id, "sample_id")
    result = _guard(
        lambda: service.update_sample_copyright(
            conn,
            sample_id=target,
            copyright=body.copyright,
            copyright_note=body.copyright_note,
        )
    )
    conn.commit()
    return result


# --------------------------------------------------------------------------
# 图组
# --------------------------------------------------------------------------
@router.get("/products/{product_id}/style-thread")
def get_style_thread(
    product_id: str, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(product_id, "product_id")
    return _guard(lambda: service.style_thread(conn, target))


@router.get("/sets")
def list_sets(conn: psycopg.Connection = Depends(get_db)) -> dict:
    return _guard(lambda: service.list_sets(conn))


@router.post("/sets")
def create_set(body: SetCreateIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(
        lambda: service.create_set(
            conn,
            product_id=body.product_id,
            store_id=body.store_id,
            copyright=body.copyright,
            copyright_note=body.copyright_note,
            assets=body.assets,
            style_thread=body.style_thread,
        )
    )
    conn.commit()
    return result


@router.get("/sets/{set_id}")
def get_set(set_id: str, conn: psycopg.Connection = Depends(get_db)) -> dict:
    target = _uuid(set_id, "set_id")
    return _guard(lambda: service.set_detail(conn, target))


@router.post("/sets/{set_id}/assets")
def add_assets(
    set_id: str, body: SetAssetsIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(set_id, "set_id")
    result = _guard(
        lambda: service.add_set_assets(
            conn, set_id=target, version=body.version, actions=body.actions
        )
    )
    conn.commit()
    return result


@router.post("/sets/{set_id}/handoff")
def handoff_set(
    set_id: str, body: SetHandoffIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(set_id, "set_id")
    result = _guard(
        lambda: service.handoff_set(
            conn, set_id=target, store_id=body.store_id, account_id=body.account_id
        )
    )
    conn.commit()
    return result


# --------------------------------------------------------------------------
# 视频生产单
# --------------------------------------------------------------------------
@router.get("/productions")
def list_productions(
    store_id: str = Query(...),
    stage: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(
        lambda: service.list_productions(conn, store_id=store_id, stage=stage)
    )


@router.post("/productions")
def create_production(
    body: ProductionCreateIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.create_production(
            conn,
            store_id=body.store_id,
            product_id=body.product_id,
            set_id=body.set_id,
            audience=body.audience,
            scene=body.scene,
            selling_points=body.selling_points,
            duration_sec=body.duration_sec,
            ratio=body.ratio,
        )
    )
    conn.commit()
    return result


@router.post("/productions/{production_id}/direction")
def production_direction(
    production_id: str, body: DirectionIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(production_id, "production_id")
    result = _guard(
        lambda: service.direction(conn, target, direction_value=body.direction)
    )
    conn.commit()
    return result


@router.post("/productions/{production_id}/prompt")
def production_prompt(
    production_id: str, body: PromptIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(production_id, "production_id")
    result = _guard(
        lambda: service.prompt(conn, target, text=body.text, reason=body.reason)
    )
    conn.commit()
    return result


@router.post("/productions/{production_id}/qc")
def production_qc(
    production_id: str, body: QcIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(production_id, "production_id")
    result = _guard(
        lambda: service.qc(
            conn, target, must_fix=body.must_fix, confirmed_by=body.confirmed_by
        )
    )
    conn.commit()
    return result


@router.post("/productions/{production_id}/generate")
def production_generate(
    production_id: str, body: GenerateIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(production_id, "production_id")
    result = _guard(
        lambda: service.generate(
            conn, target, external_link=body.external_link, points=body.points
        )
    )
    conn.commit()
    return result


@router.post("/productions/{production_id}/return")
def production_return(
    production_id: str, body: ReturnIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(production_id, "production_id")
    result = _guard(
        lambda: service.return_video(
            conn,
            target,
            duration_sec=body.duration_sec,
            width=body.width,
            height=body.height,
            ratio=body.ratio,
            watermark=body.watermark,
            file_id=body.file_id,
        )
    )
    conn.commit()
    return result


@router.get("/productions/{production_id}/trace")
def production_trace(
    production_id: str, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    target = _uuid(production_id, "production_id")
    return _guard(lambda: service.production_trace(conn, target))


@router.post("/productions/{production_id}/handoff")
def production_handoff(
    production_id: str,
    body: ProductionHandoffIn,
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target = _uuid(production_id, "production_id")
    result = _guard(
        lambda: service.handoff_production(
            conn, production_id=target, store_id=body.store_id, account_id=body.account_id
        )
    )
    conn.commit()
    return result
