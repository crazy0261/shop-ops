"""B5A 资金：成本卡、结算单、对账、汇率与利润表。"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime, timezone
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import get_db
from app.api.errors import AppError
from app.domains.finance.application import service
from app.domains.finance.infrastructure import repo

router = APIRouter(prefix="/api/v1/finance", tags=["finance"])


def _guard(call):
    try:
        return call()
    except service.FinanceNotFound as exc:
        raise AppError(404, "not_found", str(exc)) from exc
    except service.FinanceConflict as exc:
        raise AppError(409, "state.conflict", str(exc)) from exc
    except service.FinanceBadRequest as exc:
        raise AppError(400, "request.invalid", str(exc)) from exc


class CostCardIn(BaseModel):
    store_id: str
    effective_date: str
    purchase: str | None = None
    first_leg: str | None = None
    packing: str | None = None
    source: str


class SettlementImportIn(BaseModel):
    store_id: str
    platform_no: str
    period_start: str
    period_end: str
    currency: str
    gross: str | None = None
    fee: str | None = None
    refund: str | None = None
    net: str | None = None
    lines: list[dict] = Field(default_factory=list)
    raw: dict = Field(default_factory=dict)


class ReconcileIn(BaseModel):
    store_id: str
    period: str


class FxIn(BaseModel):
    base_currency: str
    quote_currency: str
    rate: str
    source: str = "manual"


@router.get("/cost-cards")
def cost_cards(
    store_id: str = Query(...),
    product_id: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(lambda: service.cost_cards(conn, store_id, product_id))


@router.put("/cost-cards/{product_id}")
def save_cost_card(
    product_id: str, body: CostCardIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.save_cost_card(conn, store_id=body.store_id, product_id=product_id, body=body.model_dump())
    )
    conn.commit()
    return result


@router.get("/settlements")
def settlements(
    store_id: str = Query(...),
    period: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(lambda: service.settlements(conn, store_id=store_id, period=period))


@router.post("/settlements/import")
def import_settlement(
    body: SettlementImportIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(
        lambda: service.import_settlement(conn, store_id=body.store_id, body=body.model_dump())
    )
    conn.commit()
    return result


@router.post("/reconcile")
def reconcile(body: ReconcileIn, conn: psycopg.Connection = Depends(get_db)) -> dict:
    result = _guard(
        lambda: service.reconcile(conn, store_id=body.store_id, period=body.period)
    )
    conn.commit()
    return result


@router.get("/reconcile")
def reconcile_runs(
    store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    return _guard(lambda: service.list_runs(conn, store_id=store_id))


@router.get("/reconcile/{run_id}")
def reconcile_detail(
    run_id: str, store_id: str = Query(...), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    return _guard(lambda: service.run_detail(conn, store_id=store_id, run_id=run_id))


@router.get("/entries")
def entries(
    store_id: str = Query(...),
    period: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(lambda: service.entries(conn, store_id=store_id, period=period))


@router.put("/fx-rates/{rate_date}")
def put_fx(
    rate_date: str, body: FxIn, conn: psycopg.Connection = Depends(get_db)
) -> dict:
    result = _guard(lambda: service.put_fx(conn, rate_date=rate_date, body=body.model_dump()))
    conn.commit()
    return result


@router.get("/fx-rates")
def fx_rates(
    period: str | None = Query(default=None), conn: psycopg.Connection = Depends(get_db)
) -> dict:
    return _guard(lambda: service.fx_rates(conn, period=period))


@router.get("/pnl")
def pnl(
    store_id: str = Query(...),
    period: str = Query(...),
    conn: psycopg.Connection = Depends(get_db),
) -> dict:
    return _guard(lambda: service.pnl(conn, store_id=store_id, period=period))


@router.get("/export")
def export(
    store_id: str = Query(...),
    kind: str = Query(...),
    period: str | None = Query(default=None),
    run_id: str | None = Query(default=None),
    conn: psycopg.Connection = Depends(get_db),
) -> StreamingResponse:
    store = _guard(lambda: service.cost_cards(conn, store_id))  # 校验店铺
    del store
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    if kind == "pnl":
        data = _guard(lambda: service.pnl(conn, store_id=store_id, period=period or ""))
        writer.writerow(["明细", "结算单", "商品", "发生日", "币种", "净额", "落地成本", "汇率", "净额人民币", "毛利人民币", "是否完整"])
        for row in data["rows"]:
            writer.writerow(
                [
                    row["line_id"], row["settlement_no"], row["product_id"], row["occurred_on"],
                    row["currency"], row["net"], row["landed_cost"], row["fx_rate"],
                    row["net_cny"], row["gross_profit_cny"], row["complete"],
                ]
            )
        writer.writerow([])
        writer.writerow(["合计", "", "", "", "", "", "", "", data["totals"]["revenue_cny"], data["totals"]["profit_cny"], data["complete"]])
        filename = f"W10_利润表_{stamp}.csv"
    elif kind == "reconcile":
        if not run_id:
            raise AppError(400, "request.invalid", "缺 run_id")
        data = _guard(lambda: service.run_detail(conn, store_id=store_id, run_id=run_id))
        writer.writerow(["明细", "状态", "入账", "单据净额", "差额", "日期差"])
        for row in data["details"]:
            writer.writerow([row["line_id"], row["status"], row.get("entry_id"), row.get("line_net"), row.get("amount_diff"), row.get("date_diff")])
        filename = f"W10_对账明细_{stamp}.csv"
    elif kind == "entries":
        data = _guard(lambda: service.entries(conn, store_id=store_id, period=period))
        writer.writerow(["发生日", "类型", "金额", "币种", "汇率", "来源"])
        for row in data["items"]:
            writer.writerow([row["occurred_on"], row["entry_type"], row["amount"], row["currency"], row["fx_rate_used"], row["source"]])
        filename = f"W10_资金流水_{stamp}.csv"
    else:
        raise AppError(400, "request.invalid", "kind 只能是 pnl / reconcile / entries")
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
