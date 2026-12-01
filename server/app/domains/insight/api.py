"""B5B 经营洞察：指标、日报、诊断、缺口与导出。"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.insight.application import service

router = APIRouter(prefix="/api/v1/insight", tags=["insight"])


def _guard(call):
    try:
        return call()
    except service.InsightNotFound as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    except service.InsightConflict as exc:
        raise AppError(409, "state.conflict", str(exc)) from exc
    except service.InsightBadRequest as exc:
        raise AppError(400, "request.invalid", str(exc)) from exc


class MetricsImportIn(BaseModel):
    store_id: str
    filename: str = "metrics.json"
    mapping_version: str = "v1"
    mapping: dict = Field(default_factory=dict)
    rows: list[dict] = Field(default_factory=list)


class GenerateIn(BaseModel):
    store_id: str


class ExportIn(BaseModel):
    store_id: str
    report_date: str
    kind: str = "report"


@router.get("/metrics")
def metrics(
    store_id: str = Query(...),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(lambda: service.metrics(conn, store_id=store_id, start=start, end=end))


@router.post("/metrics/import")
def import_metrics(
    body: MetricsImportIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.import_metrics(conn, store_id=body.store_id, body=body.model_dump())
    )
    conn.commit()
    return result


@router.get("/reports")
def reports(
    store_id: str = Query(...),
    limit: int = Query(default=10, ge=1, le=30),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(lambda: service.list_reports(conn, store_id=store_id, limit=limit))


@router.get("/reports/{report_date}")
def report_detail(
    report_date: str, store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    return _guard(
        lambda: service.report_detail(conn, store_id=store_id, report_date=report_date)
    )


@router.post("/reports/{report_date}/generate")
def generate_report(
    report_date: str,
    body: GenerateIn | None = None,
    store_id: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    target_store = store_id or (body.store_id if body else None)
    result = _guard(
        lambda: service.generate(conn, store_id=target_store, report_date=report_date)
    )
    conn.commit()
    return result


@router.post("/reports/backfill")
def backfill(
    store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(lambda: service.backfill(conn, store_id=store_id))
    conn.commit()
    return result


@router.get("/diagnostics/{diagnostic_id}")
def diagnostic(
    diagnostic_id: str, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    return _guard(lambda: service.diagnostic_detail(conn, diagnostic_id))


@router.get("/diagnostics/{diagnostic_id}/trace")
def diagnostic_trace(
    diagnostic_id: str, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    return _guard(lambda: service.diagnostic_detail(conn, diagnostic_id))


@router.get("/gaps")
def gaps(
    store_id: str = Query(...),
    date: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(lambda: service.gaps(conn, store_id=store_id, report_date=date))


@router.post("/export")
def export(body: ExportIn, conn: psycopg.Connection = Depends(get_db)) -> StreamingResponse:
    detail = _guard(
        lambda: service.report_detail(
            conn, store_id=body.store_id, report_date=body.report_date
        )
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    if body.kind == "metrics":
        writer.writerow(["商品", "日期", "GMV", "订单", "曝光", "广告花费", "归因GMV"])
        for row in detail["metrics"]:
            writer.writerow([
                row["title"], row["stat_date"], row["gmv"], row["orders"],
                row["visitors"], row["ad_spend"], row["ad_gmv"],
            ])
        filename = f"W11_指标明细_{stamp}.csv"
    else:
        writer.writerow(["日期", "状态", "诊断", "级别", "指标", "当前值", "基线值", "变化", "源行"])
        for item in detail["diagnostics"]:
            writer.writerow([
                detail["report_date"], detail["status"], item["title"], item["level"],
                item["metric"], item["current_value"], item["baseline_value"],
                item["delta"], item["source_row"],
            ])
        filename = f"W11_经营日报_{stamp}.csv"
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
