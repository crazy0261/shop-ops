"""W10 资金与算账接口：/api/v1/m7/*。

只读沙箱：不提供提现/支付/改密码接口；凭证不入库。
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from core import workspace
from core.errors import BadRequest
from modules.m0_core.exporter import write_csv
from modules.m7_finance import ledger

bp = Blueprint("m7_finance", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _ws() -> str:
    return workspace.resolve_workspace()


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'Content-Type: application/json，body 形如 {"product_id": 1}',
                         code="E_BODY")
    return data


@bp.get("/api/v1/m7/status")
def status():
    ws = _ws()
    return ok(ledger.status(ws), {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m7/seed_demo")
def seed_demo():
    ws = _ws()
    return ok(ledger.seed_demo(ws, actor="api"), {"workspace_id": ws, "mode": "sandbox"})


@bp.get("/api/v1/m7/cost_cards")
def cost_cards():
    ws = _ws()
    return ok(ledger.list_cost_cards(ws), {"workspace_id": ws})


@bp.post("/api/v1/m7/cost_card_upsert")
def cost_card_upsert():
    ws = _ws()
    return ok(ledger.upsert_cost_card(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.get("/api/v1/m7/pnl")
def pnl():
    ws = _ws()
    return ok(ledger.pnl(ws, request.args.get("period", "month"), request.args.get("anchor")),
              {"workspace_id": ws, "gmv_max_label": ledger.GMV_MAX_LABEL})


@bp.get("/api/v1/m7/entries")
def entries():
    ws = _ws()
    try:
        limit = int(request.args.get("limit", 100))
    except (TypeError, ValueError) as exc:
        raise BadRequest("limit 必须是整数", "?limit=100", code="E_PAGE") from exc
    return ok(ledger.list_entries(ws, limit), {"workspace_id": ws})


@bp.get("/api/v1/m7/reconciliation")
def reconciliation_get():
    ws = _ws()
    return ok(ledger.reconciliation(ws, int(request.args.get("days", 30)), persist=False),
              {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m7/reconciliation_run")
def reconciliation_run():
    ws = _ws()
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        raise BadRequest("请求体必须是 JSON 对象", "body 可为空，或 {\"days\":30}", code="E_BODY")
    return ok(ledger.reconciliation(ws, int(body.get("days") or 30), persist=True, actor="api"),
              {"workspace_id": ws, "mode": "sandbox"})


@bp.post("/api/v1/m7/fx_rate_upsert")
def fx_rate_upsert():
    ws = _ws()
    return ok(ledger.upsert_fx_rate(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.get("/api/v1/m7/fx_rates")
def fx_rates():
    ws = _ws()
    from core import db

    rows = db.query(
        "SELECT currency, rate_date, rate_to_cny, source, is_test FROM m7_fx_rates "
        "WHERE workspace_id = ? ORDER BY rate_date DESC LIMIT 60", (ws,)
    )
    return ok(rows, {"workspace_id": ws})


@bp.get("/api/v1/m7/wf_sandbox")
def wf_sandbox():
    ws = _ws()
    method = request.args.get("method", "balance")
    kwargs = {}
    if request.args.get("statement_no"):
        kwargs["statement_no"] = request.args["statement_no"]
    return ok(ledger.sandbox_account(ws, method, **kwargs), {"workspace_id": ws, "mode": "sandbox", "readonly": True})


@bp.get("/api/v1/m7/export")
def export():
    ws = _ws()
    kind = (request.args.get("kind") or "pnl").strip()
    if kind == "pnl":
        data = ledger.pnl(ws, request.args.get("period", "month"), request.args.get("anchor"))
        rows = []
        for line in data["revenue"]["lines"]:
            rows.append({"type": "收入", "ref": line["statement_no"], "date": line["date"],
                         "amount": line["gross"], "fee": line["fee"], "fx": line["fx_rate"],
                         "cny": line["revenue_cny"]})
        for line in data["cost"]["lines"]:
            rows.append({"type": "落地成本", "ref": line["batch_no"], "date": "", "amount": line["landed_cost_cny"],
                         "fee": "", "fx": "", "cny": line["cogs_cny"]})
        for line in data["ad_lines"]:
            rows.append({"type": "广告", "ref": line["entry_id"], "date": line["date"], "amount": line["amount"],
                         "fee": "", "fx": "", "cny": line["cny"]})
        for line in data["refund_lines"]:
            rows.append({"type": "退款", "ref": line["entry_id"], "date": line["date"], "amount": line["amount"],
                         "fee": "", "fx": "", "cny": line["cny"]})
        columns = [("类型", "type"), ("单据/批次", "ref"), ("日期", "date"), ("原币金额", "amount"),
                   ("手续费", "fee"), ("汇率", "fx"), ("人民币", "cny")]
        info = write_csv("W10_利润表", columns, rows)
    elif kind == "recon":
        data = ledger.reconciliation(ws, int(request.args.get("days", 30)), persist=False)
        rows = [{**row, "fee_diff": next((d["fee_diff"] for d in data["differences"]
                                          if d["statement_no"] == row["statement_no"]), "")}
                for row in data["rows"]]
        columns = [("结算单", "statement_no"), ("结算日", "settlement_date"), ("平台净额", "net"),
                   ("手续费", "fee"), ("入账单", "entry_id"), ("入账金额", "entry_amount"),
                   ("入账日期", "entry_date"), ("匹配结果", "match_label"), ("手续费差", "fee_diff")]
        info = write_csv("W10_对账明细", columns, rows)
    else:
        rows = ledger.list_entries(ws, 500)
        columns = [("流水ID", "id"), ("方向", "direction"), ("金额", "amount"), ("币种", "currency"),
                   ("汇率", "fx_rate"), ("手续费", "fee"), ("类型", "ref_type"), ("关联单号", "ref_id"),
                   ("发生时间", "occurred_at"), ("测试", "is_test")]
        info = write_csv("W10_资金流水", columns, rows)
    return ok(info, {"workspace_id": ws})
