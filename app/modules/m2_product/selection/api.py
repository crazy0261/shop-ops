"""W5 v2 接口：/api/v1/m3/selection_*（参考包 ch7.7）。

同时保留 /api/v1/m2/selection_* 别名，避免 v1 下游断链；两套走同一套实现。
成功 {ok,data,meta}；失败 {ok:false,error:{code,message,hint}}。
"""

from __future__ import annotations

import hashlib
import json

from flask import Blueprint, jsonify, request

from core import db, events, workspace
from core.errors import AppError, BadRequest, NotFound
from modules.m0_core.exporter import write_csv
from modules.m2_product.selection import cost_model, inputs as sel_inputs, rates, scoring, store

bp = Blueprint("m2_selection", __name__, url_prefix="")

MAX_BATCH = 200


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _page() -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(200, int(request.args.get("size", 50))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("分页参数必须是整数", "?page=1&size=50", code="E_PAGE") from exc
    return page, size


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", '形如 {"product_id":12}', code="E_BODY")
    return data


def _products(ws: str) -> list[dict]:
    return db.query(
        "SELECT id, title, category_id, cost_cny, weight_g, dims_json, status, is_test, source_type, source_ref, updated_at "
        "FROM products WHERE workspace_id = ? AND status != 'archived' ORDER BY id",
        (ws,),
    )


def _rates_payload() -> dict:
    return {
        "fx": str(rates.FX_USD_CNY),
        "first_leg_tiers": [{"max_kg": limit, "rmb_per_kg": str(value)} for limit, value in rates.FIRST_LEG_TIERS],
        "last_mile_tiers": [{"max_kg": limit, "usd": str(value)} for limit, value in rates.FULFILLMENT_TIERS],
        "ad_rate": str(rates.DEFAULT_AD_RATE),
        "return_rate": str(rates.DEFAULT_RETURN_RATE),
        "referral_default": str(rates.DEFAULT_REFERRAL_RATE),
        "volumetric_divisor": str(rates.VOLUMETRIC_DIVISOR),
        "default_weight_g": str(rates.DEFAULT_WEIGHT_G),
        "default_dims_cm": {k: str(v) for k, v in rates.DEFAULT_DIMS_CM.items()},
        "source_note": "演示口径；有真实物流/财务报价后替换，页面每一项都带 source/est",
    }


def _quality_text(card: dict) -> str:
    dq = card.get("data_quality") or {}
    parts = []
    if dq.get("missing"):
        parts.append(f"待补{len(dq['missing'])}")
    if dq.get("defaults"):
        parts.append(f"默认{len(dq['defaults'])}")
    if dq.get("demo_inputs"):
        parts.append("演示值")
    return "、".join(parts) or "完整"


def _rank_row(card: dict) -> dict:
    summary = (card.get("cost") or {}).get("summary") or {}
    dims = {d.get("key"): d.get("score") for d in card.get("dimensions") or []}
    sup = card.get("supplier") or {}
    costs = {item.get("key"): item.get("amount") for item in (card.get("cost") or {}).get("items") or []}
    return {
        "card_id": card.get("id"),
        "run_id": card.get("run_id"),
        "product_id": (card.get("product") or {}).get("id") or card.get("product_id"),
        "title": (card.get("product") or {}).get("title") or "",
        "category_id": (card.get("product") or {}).get("category_id"),
        "is_test": 1 if (card.get("product") or {}).get("is_test") else 0,
        "costs": costs,
        "landed_cost": summary.get("landed_cost"),
        "break_even_price": summary.get("break_even_price"),
        "market_price": summary.get("market_price"),
        "margin_pct": summary.get("margin_pct"),
        "safety_cushion": summary.get("safety_cushion"),
        "margin_score": dims.get("margin"),
        "competition_score": dims.get("competition"),
        "content_score": dims.get("content"),
        "total": card.get("total"),
        "decision": card.get("decision"),
        "decision_label": card.get("decision_label") or scoring.DECISION_LABELS.get(card.get("decision")),
        "blocked_reason": card.get("blocked_reason") or "",
        "reason": card.get("reason") or "",
        "supplier_total": sup.get("total"),
        "supplier_grade": sup.get("grade"),
        "supplier_grade_label": sup.get("grade_label"),
        "data_quality": _quality_text(card),
        "inputs_hash": card.get("inputs_hash"),
        "hard_gate": (card.get("hard_gate") or {}).get("code"),
    }


def _card_for(product_id: int, ws: str) -> dict:
    snapshot = sel_inputs.snapshot(product_id, ws)
    card = scoring.evaluate(snapshot)
    card["market_inputs"] = {k: v.get("value") for k, v in snapshot["market"].items()}
    card["market_input_sources"] = {k: v.get("source") for k, v in snapshot["market"].items()}
    card["market_keys"] = store.INPUT_KEYS
    card["field_sources"] = {
        k: {"source": v.get("source"), "confidence": v.get("confidence")}
        for k, v in snapshot["fields"].items()
    }
    return card


def _decorate_stored(card: dict, ws: str) -> dict:
    product_id = card.get("product_id") or (card.get("product") or {}).get("id")
    market = store.get_market_inputs(int(product_id), ws) if product_id else {}
    card["market_inputs"] = {k: v.get("value") for k, v in market.items()}
    card["market_input_sources"] = {k: v.get("source") for k, v in market.items()}
    card["market_keys"] = store.INPUT_KEYS
    card["field_sources"] = {
        k: {"source": v.get("source"), "confidence": v.get("confidence")}
        for k, v in sel_inputs.load_fields(int(product_id), ws).items()
    } if product_id else {}
    return card


# ---------------------------------------------------------------- 概览与口径

@bp.get("/api/v1/m3/selection_overview")
@bp.get("/api/v1/m2/selection_overview")
def selection_overview():
    ws = workspace.resolve_workspace()
    products = _products(ws)
    real = [p for p in products if not p["is_test"]]
    demo = [p for p in products if p["is_test"]]
    market_map = {row["product_id"] for row in db.query(
        "SELECT DISTINCT product_id FROM m2_market_inputs WHERE workspace_id = ? AND key = 'market_price'", (ws,)
    )}
    with_cost = [p for p in products if (p.get("cost_cny") or "").strip() not in {"", "0"}]
    with_market = [p for p in products if p["id"] in market_map]
    with_media_rows = db.query(
        "SELECT product_id, COUNT(*) AS n FROM media_assets WHERE workspace_id = ? AND product_id IS NOT NULL GROUP BY product_id",
        (ws,),
    )
    with_media = {row["product_id"]: int(row["n"]) for row in with_media_rows}
    latest = store.list_runs_v2(1, ws)
    latest_cards = store.list_cards(latest[0]["id"], ws) if latest else []
    counts = {code: sum(1 for c in latest_cards if c.get("decision") == code) for code in scoring.DECISIONS}

    return ok({
        "workspace_id": ws,
        "products_total": len(products),
        "products_real": len(real),
        "products_demo": len(demo),
        "gap_to_20": {"real": max(0, 20 - len(real)), "demo": max(0, 20 - len(demo))},
        "coverage": {
            "with_cost": len(with_cost),
            "with_market_price": len(with_market),
            "with_media": len(with_media),
            "cost_ratio": round(len(with_cost) / len(products), 3) if products else 0,
            "market_ratio": round(len(with_market) / len(products), 3) if products else 0,
        },
        "source_mix": {
            "real": len(real),
            "demo": len(demo),
            "missing_real": "" if real else "真实货盘 0 条；演示夹具 is_test=1，不得冒充真实市场数据",
        },
        "engine_version": cost_model.ENGINE_VERSION,
        "weights": scoring.WEIGHTS,
        "latest_run": latest[0] if latest else None,
        "decision_counts": {scoring.DECISION_LABELS[k]: v for k, v in counts.items()},
        "decision_codes": counts,
        "data_gap_notice": "缺采购价不出分（blocked_reason），不猜价；缺市场价最高 watch；默认/演示数据一律在卡片与 CSV 标注来源。",
        "next_step": ("点「生成排名」落 selection_runs / selection_cards；卡片里六项成本、来源和 est 均可展开核对。"),
    })


@bp.get("/api/v1/m3/selection_rates")
@bp.get("/api/v1/m2/selection_rates")
def selection_rates():
    return ok({"rates": rates.describe(), "rates_json": _rates_payload(), "engine_version": cost_model.ENGINE_VERSION})


@bp.get("/api/v1/m3/selection_products")
@bp.get("/api/v1/m2/selection_products")
def selection_products():
    ws = workspace.resolve_workspace()
    rows = _products(ws)
    market_rows = db.query(
        "SELECT product_id, key, value, source FROM m2_market_inputs WHERE workspace_id = ?", (ws,)
    )
    market_map: dict[int, dict] = {}
    for row in market_rows:
        market_map.setdefault(row["product_id"], {})[row["key"]] = {"value": row["value"], "source": row["source"]}
    cards = {c["product_id"]: c for c in store.list_cards(workspace_id=ws, limit=500)}
    out = []
    for p in rows:
        mi = market_map.get(p["id"], {})
        latest = cards.get(p["id"]) or {}
        out.append({
            "id": p["id"], "title": p["title"], "category_id": p["category_id"],
            "status": p["status"], "is_test": bool(p["is_test"]), "source_type": p["source_type"],
            "has_cost": bool((p.get("cost_cny") or "").strip()),
            "has_market_price": bool((mi.get("market_price") or {}).get("value")),
            "market_price": (mi.get("market_price") or {}).get("value"),
            "latest_decision": latest.get("decision"), "latest_total": latest.get("total"),
            "supplier_total": (latest.get("supplier") or {}).get("total"),
        })
    return ok(out, {"total": len(out), "workspace_id": ws})


# ---------------------------------------------------------------- 单卡与批量

@bp.get("/api/v1/m3/selection_card")
@bp.get("/api/v1/m2/selection_card")
def selection_card():
    ws = workspace.resolve_workspace()
    card_id = request.args.get("card_id") or request.args.get("id")
    product_id = request.args.get("product_id")
    if card_id:
        stored = store.get_card(int(card_id), ws)
        if not stored:
            raise NotFound(f"选品卡不存在：#{card_id}", "先跑批量评分，或刷新页面")
        card = _decorate_stored(stored, ws)
    elif product_id:
        stored = store.latest_card_for_product(int(product_id), ws)
        card = _decorate_stored(stored, ws) if stored else _card_for(int(product_id), ws)
    else:
        raise BadRequest("缺少 card_id 或 product_id", "?card_id=12 或 ?product_id=34")
    events.emit("selection.card_viewed", "product", card.get("product_id") or card["product"]["id"],
                {"product_id": card.get("product_id") or card["product"]["id"], "decision": card.get("decision")},
                actor="api", workspace_id=ws)
    return ok(card)


@bp.get("/api/v1/m3/selection_cards")
@bp.get("/api/v1/m2/selection_cards")
def selection_cards():
    ws = workspace.resolve_workspace()
    run_id = request.args.get("run_id")
    cards = store.list_cards(int(run_id) if run_id else None, ws)
    return ok([_rank_row(c) for c in cards], {"total": len(cards), "workspace_id": ws})


@bp.post("/api/v1/m3/selection_batch")
@bp.post("/api/v1/m2/selection_batch")
def selection_batch():
    ws = workspace.resolve_workspace()
    body = _body()
    ids = body.get("product_ids")
    all_products = _products(ws)
    if ids:
        if not isinstance(ids, list) or len(ids) > MAX_BATCH:
            raise BadRequest(f"product_ids 最多 {MAX_BATCH} 个", "分批跑")
        wanted = {int(i) for i in ids}
        chosen = [p for p in all_products if p["id"] in wanted]
        if len(chosen) != len(wanted):
            found = {p["id"] for p in chosen}
            missing = sorted(wanted - found)
            raise BadRequest(f"这些商品不在当前工作区：{missing}", "刷新商品列表后重选")
    else:
        chosen = all_products

    if not chosen:
        raise BadRequest(
            "当前工作区没有商品",
            "等 G1 交付 products，或先跑演示种子：.venv/bin/python -m modules.m2_product.selection.demo_seed",
            code="E_NO_PRODUCTS",
        )

    cards = [_card_for(p["id"], ws) for p in chosen]
    ranking = sorted(
        (_rank_row(c) for c in cards),
        key=lambda r: (r["decision"] == "pass", r["total"] is None, -(r["total"] or 0),
                       -(r["margin_score"] or 0), r["product_id"]),
    )
    for index, row in enumerate(ranking, start=1):
        row["rank"] = index

    counts = {code: sum(1 for r in ranking if r["decision"] == code) for code in scoring.DECISIONS}
    agg_hash = hashlib.sha256(
        json.dumps([c["inputs_hash"] for c in sorted(cards, key=lambda x: x["product"]["id"])],
                   sort_keys=True).encode("utf-8")
    ).hexdigest()
    summary = {
        "ranking": ranking,
        "counts": counts,
        "counts_label": {scoring.DECISION_LABELS[k]: v for k, v in counts.items()},
        "product_count": len(ranking),
        "weights": scoring.WEIGHTS,
        "input_hashes": {c["product"]["id"]: c["inputs_hash"] for c in cards},
        "demo_count": sum(1 for c in cards if c["product"]["is_test"]),
        "missing_cost_count": sum(1 for c in cards if "cost_cny（采购价）" in (c["data_quality"]["missing"] or [])),
        "missing_market_count": sum(1 for c in cards if "market_price（市场价）" in (c["data_quality"]["missing"] or [])),
        "supplier_avg": round(sum((c.get("supplier") or {}).get("total") or 0 for c in cards) / len(cards), 1),
    }
    run = store.save_run_v2(cost_model.ENGINE_VERSION, scoring.WEIGHTS, _rates_payload(), agg_hash,
                            len(ranking), summary, actor=str(body.get("actor") or "api"), workspace_id=ws)
    store.save_cards(run["id"], cards, ws)
    stored_cards = store.list_cards(run["id"], ws)
    stored_rank = [_rank_row(c) for c in stored_cards]
    stored_rank.sort(key=lambda r: (r["decision"] == "pass", r["total"] is None, -(r["total"] or 0),
                                    -(r["margin_score"] or 0), r["product_id"]))
    for index, row in enumerate(stored_rank, start=1):
        row["rank"] = index

    return ok({
        "run_id": run["id"],
        "inputs_hash": agg_hash,
        "engine_version": cost_model.ENGINE_VERSION,
        "weights": scoring.WEIGHTS,
        "rates": _rates_payload(),
        "product_count": len(ranking),
        "counts": counts,
        "counts_label": summary["counts_label"],
        "ranking": stored_rank,
        "demo_count": summary["demo_count"],
        "missing_cost_count": summary["missing_cost_count"],
        "missing_market_count": summary["missing_market_count"],
        "supplier_avg": summary["supplier_avg"],
        "created_at": run["created_at"],
    }, {"workspace_id": ws, "recompute": "同一份输入再跑一次，inputs_hash 与每行分数必须一致"})


@bp.get("/api/v1/m3/selection_runs")
@bp.get("/api/v1/m2/selection_runs")
def selection_runs():
    ws = workspace.resolve_workspace()
    page, size = _page()
    rows = store.list_runs_v2(size, ws)
    total = db.query_one("SELECT COUNT(*) AS n FROM selection_runs WHERE workspace_id = ?", (ws,))
    return ok(rows, {"total": int(total["n"]) if total else 0, "page": page, "size": size})


@bp.get("/api/v1/m3/selection_run")
@bp.get("/api/v1/m2/selection_run")
def selection_run():
    ws = workspace.resolve_workspace()
    run_id = request.args.get("run_id")
    if not run_id:
        raise BadRequest("缺少 run_id", "?run_id=3；先跑批量评分")
    try:
        run = store.get_run_v2(int(run_id), ws)
    except ValueError as exc:
        raise BadRequest(f"run_id 必须是整数：{run_id}", "从批次列表里选") from exc
    if not run:
        raise NotFound(f"评分批次不存在：#{run_id}", "刷新批次列表后重试")
    return ok(run)


# ---------------------------------------------------------------- 市场输入

@bp.get("/api/v1/m3/market_inputs")
@bp.get("/api/v1/m2/market_inputs")
def market_inputs_get():
    ws = workspace.resolve_workspace()
    pid = request.args.get("product_id")
    if not pid:
        raise BadRequest("缺少 product_id", "?product_id=12")
    return ok({
        "product_id": int(pid),
        "keys": store.INPUT_KEYS,
        "numeric_keys": sorted(store.NUMERIC_KEYS),
        "inputs": store.get_market_inputs(int(pid), ws),
    })


@bp.post("/api/v1/m3/market_inputs_save")
@bp.post("/api/v1/m2/market_inputs_save")
def market_inputs_save():
    ws = workspace.resolve_workspace()
    body = _body()
    pid = body.get("product_id")
    if not pid:
        raise BadRequest("缺少 product_id", "body 形如 {\"product_id\":12,\"inputs\":{\"market_price\":\"29.99\"}}")
    result = store.save_market_inputs(int(pid), body.get("inputs") or {}, actor="api", workspace_id=ws)
    card = _card_for(int(pid), ws)
    return ok({"product_id": result["product_id"], "changed": result["changed"],
               "inputs": result["inputs"], "card": card})


# ---------------------------------------------------------------- CSV 导出

@bp.get("/api/v1/m3/export")
@bp.get("/api/v1/m3/selection_export")
@bp.get("/api/v1/m2/selection_export")
def selection_export():
    ws = workspace.resolve_workspace()
    run_id = request.args.get("run_id")
    run = store.get_run_v2(int(run_id), ws) if run_id else None
    if run is None:
        latest = store.list_runs_v2(1, ws)
        run = store.get_run_v2(int(latest[0]["id"]), ws) if latest else None
    if run is None:
        raise BadRequest("还没有评分批次", "先点「生成排名」，再导出 CSV", code="E_NO_RUN")

    cards = store.list_cards(run["id"], ws)
    rows = []
    for card in cards:
        row = _rank_row(card)
        for key in ("purchase", "first_leg", "last_mile", "commission", "ad", "return"):
            row[key] = (row.get("costs") or {}).get(key)
        rows.append(row)
    columns = [
        ("排名", "rank"), ("商品ID", "product_id"), ("商品", "title"), ("类目", "category_id"),
        ("采购价", "purchase"), ("头程", "first_leg"), ("尾程", "last_mile"), ("平台佣金", "commission"),
        ("广告", "ad"), ("退货", "return"), ("落地成本", "landed_cost"), ("毛利率", "margin_pct"),
        ("保本价", "break_even_price"), ("市场价", "market_price"), ("安全垫", "safety_cushion"),
        ("毛利空间分", "margin_score"), ("竞争强度分", "competition_score"), ("内容潜力分", "content_score"),
        ("总分", "total"), ("结论", "decision"), ("结论标签", "decision_label"),
        ("供应商总分", "supplier_total"), ("供应商等级", "supplier_grade"),
        ("blocked_reason", "blocked_reason"), ("理由", "reason"), ("数据质量", "data_quality"),
        ("输入指纹", "inputs_hash"), ("硬门槛", "hard_gate"),
    ]
    info = write_csv(f"W5v2_选品排名_{ws}", columns, rows)
    events.emit("selection.csv_export", "selection_run", run["id"],
                {"run_id": run["id"], "rows": info["rows"], "name": info["name"]},
                actor="api", workspace_id=ws)
    return ok(info, {"run_id": run["id"], "columns": len(columns)})


@bp.errorhandler(AppError)
def handle_app_error(exc: AppError):
    return jsonify(exc.payload()), exc.http_status


store.ensure_tables()
