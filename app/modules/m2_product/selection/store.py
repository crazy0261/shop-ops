"""W5 自己那层的表（带 m2_ 前缀，契约第三节允许模块加表）：

- m2_market_inputs：市场/竞争/内容的手工输入（每条都带 source，默认 demo/manual）
- m2_selection_runs：一次批量评分的结果快照（可复算、可导出、可回看）

不动 G1 的 products / product_fields / media_assets，只读。
"""

from __future__ import annotations

import json
from typing import Any

from core import db, events
from core.errors import BadRequest
from core.workspace import current_workspace

INPUT_KEYS: dict[str, str] = {
    "market_price": "市场价（USD）",
    "competitor_count": "同款链接数",
    "price_band_low": "价格带低端（USD）",
    "price_band_high": "价格带高端（USD）",
    "median_reviews": "头部评价中位数",
    "visual_score": "可视化程度（0–1）",
    "scenario_count": "可用场景数",
    "pain_hits": "痛点词命中数",
    "note": "备注",
}

NUMERIC_KEYS = {
    "market_price", "competitor_count", "price_band_low", "price_band_high",
    "median_reviews", "visual_score", "scenario_count", "pain_hits",
}


def ensure_tables() -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS m2_market_inputs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id TEXT NOT NULL DEFAULT 'demo',
            product_id   INTEGER NOT NULL,
            key          TEXT NOT NULL,
            value        TEXT,
            source       TEXT NOT NULL DEFAULT 'manual',
            updated_at   TEXT NOT NULL,
            UNIQUE(workspace_id, product_id, key)
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS m2_selection_runs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id  TEXT NOT NULL DEFAULT 'demo',
            engine_version TEXT NOT NULL,
            inputs_hash   TEXT NOT NULL,
            product_count INTEGER NOT NULL DEFAULT 0,
            summary_json  TEXT NOT NULL,
            actor         TEXT NOT NULL DEFAULT 'system',
            created_at    TEXT NOT NULL
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_m2_mi_product ON m2_market_inputs(workspace_id, product_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_m2_runs_ws ON m2_selection_runs(workspace_id, id DESC)")

    # v2 参考包 ch4.2：selection_runs / selection_cards。
    # 的 schema 与 P0 已落库表一致；测试临时库也从这里建同样的表。
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS selection_runs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id TEXT NOT NULL DEFAULT 'demo',
            weights_json TEXT,
            rates_json   TEXT,
            inputs_hash  TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'done',
            cards_count  INTEGER NOT NULL DEFAULT 0,
            created_by   TEXT NOT NULL DEFAULT 'system',
            is_test      INTEGER NOT NULL DEFAULT 1,
            created_at   TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS selection_cards (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id    TEXT NOT NULL DEFAULT 'demo',
            run_id          INTEGER NOT NULL,
            product_id      INTEGER NOT NULL,
            offer_id        TEXT,
            costs_json      TEXT,
            break_even      TEXT,
            market_price    TEXT,
            suggested_price TEXT,
            scores_json     TEXT,
            total           REAL,
            decision        TEXT NOT NULL DEFAULT 'watch',
            reason          TEXT,
            inputs_hash     TEXT,
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL,
            is_test         INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_selection_runs_ws ON selection_runs(workspace_id, id DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_selection_cards_run ON selection_cards(run_id, product_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_selection_cards_product ON selection_cards(workspace_id, product_id, id DESC)")


def get_market_inputs(product_id: int, workspace_id: str | None = None) -> dict[str, dict]:
    ws = workspace_id or current_workspace()
    rows = db.query(
        "SELECT key, value, source, updated_at FROM m2_market_inputs WHERE workspace_id = ? AND product_id = ?",
        (ws, product_id),
    )
    return {row["key"]: {"value": row["value"], "source": row["source"], "updated_at": row["updated_at"]} for row in rows}


def save_market_inputs(
    product_id: int,
    inputs: dict[str, Any],
    actor: str = "api",
    workspace_id: str | None = None,
    source: str = "manual",
) -> dict:
    """写市场输入；空串表示清除该项（回到"待补"）。每个写操作落一条 events。"""
    ws = workspace_id or current_workspace()
    if not isinstance(inputs, dict) or not inputs:
        raise BadRequest("inputs 不能为空", "形如 {\"market_price\":\"29.99\",\"competitor_count\":\"18\"}")

    unknown = [k for k in inputs if k not in INPUT_KEYS]
    if unknown:
        raise BadRequest(
            f"不认识的字段：{'、'.join(unknown)}",
            "只支持：" + " / ".join(INPUT_KEYS.keys()),
            code="E_MARKET_KEY",
        )

    changed: list[str] = []
    for key, raw in inputs.items():
        value = "" if raw is None else str(raw).strip()
        if key in NUMERIC_KEYS and value != "":
            try:
                float(value)
            except ValueError as exc:
                raise BadRequest(
                    f"{INPUT_KEYS[key]} 必须是数字：{value!r}",
                    "填数字（可带小数点），不确定就留空并标待补",
                    code="E_MARKET_VALUE",
                ) from exc
            if key == "visual_score" and not 0 <= float(value) <= 1:
                raise BadRequest("可视化程度必须在 0–1 之间", "0=纯功能件，1=一眼能看懂效果")

        existing = db.query_one(
            "SELECT id FROM m2_market_inputs WHERE workspace_id = ? AND product_id = ? AND key = ?",
            (ws, product_id, key),
        )
        if value == "":
            if existing:
                db.execute(
                    "DELETE FROM m2_market_inputs WHERE workspace_id = ? AND product_id = ? AND key = ?",
                    (ws, product_id, key),
                )
                changed.append(f"{key}=待补")
            continue
        if existing:
            db.execute(
                "UPDATE m2_market_inputs SET value = ?, source = ?, updated_at = ? WHERE id = ?",
                (value, source, db.now_iso(), existing["id"]),
            )
        else:
            db.execute(
                "INSERT INTO m2_market_inputs (workspace_id, product_id, key, value, source, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (ws, product_id, key, value, source, db.now_iso()),
            )
        changed.append(f"{key}={value}")

    events.emit(
        "market.input_saved",
        "product",
        product_id,
        {"product_id": product_id, "changed": changed, "source": source},
        actor=actor,
        workspace_id=ws,
    )
    return {"product_id": product_id, "changed": changed, "inputs": get_market_inputs(product_id, ws)}


def save_run(
    engine_version: str,
    inputs_hash: str,
    product_count: int,
    summary: dict,
    actor: str = "api",
    workspace_id: str | None = None,
) -> dict:
    ws = workspace_id or current_workspace()
    run_id = db.execute(
        "INSERT INTO m2_selection_runs (workspace_id, engine_version, inputs_hash, product_count, summary_json, actor, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (ws, engine_version, inputs_hash, product_count,
         json.dumps(summary, ensure_ascii=False, default=str), actor, db.now_iso()),
    )
    events.emit(
        "selection.batch_computed",
        "selection_run",
        run_id,
        {"run_id": run_id, "products": product_count, "inputs_hash": inputs_hash, "engine": engine_version},
        actor=actor,
        workspace_id=ws,
    )
    return get_run(run_id, ws) or {}


def get_run(run_id: int, workspace_id: str | None = None) -> dict | None:
    ws = workspace_id or current_workspace()
    row = db.query_one(
        "SELECT id, workspace_id, engine_version, inputs_hash, product_count, summary_json, actor, created_at "
        "FROM m2_selection_runs WHERE id = ? AND workspace_id = ?",
        (run_id, ws),
    )
    if not row:
        return None
    row["summary"] = json.loads(row.pop("summary_json") or "{}")
    return row


def list_runs(limit: int = 20, workspace_id: str | None = None) -> list[dict]:
    ws = workspace_id or current_workspace()
    rows = db.query(
        "SELECT id, workspace_id, engine_version, inputs_hash, product_count, actor, created_at "
        "FROM m2_selection_runs WHERE workspace_id = ? ORDER BY id DESC LIMIT ?",
        (ws, max(1, min(int(limit), 100))),
    )
    return rows


# ---------------------------------------------------------------- v2 参考表

def save_run_v2(engine_version: str, weights: dict, rates: dict, inputs_hash: str, cards_count: int,
                summary: dict | None = None, actor: str = "api", workspace_id: str | None = None) -> dict:
    """写 selection_runs；engine_version 与批次摘要放在 rates_json 的 _meta 里，不另造列。"""
    ws = workspace_id or current_workspace()
    rates_doc = dict(rates or {})
    rates_doc["_meta"] = {
        "engine_version": engine_version,
        "summary": summary or {},
    }
    run_id = db.execute(
        "INSERT INTO selection_runs (workspace_id, weights_json, rates_json, inputs_hash, status, cards_count, "
        "created_by, is_test, created_at) VALUES (?, ?, ?, ?, 'done', ?, ?, ?, ?)",
        (ws, json.dumps(weights, ensure_ascii=False), json.dumps(rates_doc, ensure_ascii=False, default=str),
         inputs_hash, int(cards_count), actor, 1 if ws != "demo" else 0, db.now_iso()),
    )
    events.emit("selection.run_created", "selection_run", run_id,
                {"run_id": run_id, "products": cards_count, "inputs_hash": inputs_hash,
                 "weights": weights, "engine": engine_version},
                actor=actor, workspace_id=ws)
    return get_run_v2(run_id, ws) or {}


def save_cards(run_id: int, cards: list[dict], workspace_id: str | None = None) -> int:
    """把整批卡落 selection_cards；同一 run+product 重跑时更新，不产生重复卡。"""
    ws = workspace_id or current_workspace()
    now = db.now_iso()
    count = 0
    for card in cards:
        cost = card.get("cost") or {}
        summary = cost.get("summary") or {}
        scores = {
            "weights": card.get("weights") or {},
            "dimensions": card.get("dimensions") or [],
            "supplier": card.get("supplier") or {},
            "total": card.get("total"),
            "cost_summary": summary,
            "hard_gate": card.get("hard_gate"),
            "reason": card.get("reason"),
            "blocked_reason": card.get("blocked_reason") or "",
            "data_quality": card.get("data_quality") or {},
            "engine_version": card.get("engine_version"),
            "disclaimer": card.get("disclaimer") or "",
        }
        existing = db.query_one(
            "SELECT id FROM selection_cards WHERE workspace_id = ? AND run_id = ? AND product_id = ?",
            (ws, run_id, card["product"]["id"]),
        )
        if existing:
            db.execute(
                "UPDATE selection_cards SET costs_json = ?, break_even = ?, market_price = ?, scores_json = ?, "
                "total = ?, decision = ?, reason = ?, inputs_hash = ?, updated_at = ? WHERE id = ?",
                (json.dumps(cost.get("items") or [], ensure_ascii=False), summary.get("break_even_price"),
                 summary.get("market_price"), json.dumps(scores, ensure_ascii=False, default=str),
                 card.get("total"), card.get("decision"), card.get("reason") or card.get("blocked_reason") or "",
                 card.get("inputs_hash") or "", now, existing["id"]),
            )
        else:
            db.execute(
                "INSERT INTO selection_cards (workspace_id, run_id, product_id, costs_json, break_even, market_price, "
                "scores_json, total, decision, reason, inputs_hash, created_at, updated_at, is_test) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (ws, run_id, card["product"]["id"],
                 json.dumps(cost.get("items") or [], ensure_ascii=False), summary.get("break_even_price"),
                 summary.get("market_price"), json.dumps(scores, ensure_ascii=False, default=str),
                 card.get("total"), card.get("decision"), card.get("reason") or card.get("blocked_reason") or "",
                 card.get("inputs_hash") or "", now, now),
            )
        count += 1
    return count


def get_run_v2(run_id: int, workspace_id: str | None = None) -> dict | None:
    ws = workspace_id or current_workspace()
    row = db.query_one(
        "SELECT id, workspace_id, weights_json, rates_json, inputs_hash, status, cards_count, created_by, is_test, "
        "created_at FROM selection_runs WHERE id = ? AND workspace_id = ?", (run_id, ws)
    )
    if not row:
        return None
    return _run_row(row)


def _run_row(row: dict) -> dict:
    rates_doc = json.loads(row.pop("rates_json") or "{}")
    meta = rates_doc.get("_meta") or {}
    row["weights"] = json.loads(row.pop("weights_json") or "{}")
    row["rates"] = {k: v for k, v in rates_doc.items() if k != "_meta"}
    row["engine_version"] = meta.get("engine_version") or ""
    row["summary"] = meta.get("summary") or {}
    row["product_count"] = row.get("cards_count")
    row["actor"] = row.get("created_by")
    return row


def list_runs_v2(limit: int = 20, workspace_id: str | None = None) -> list[dict]:
    ws = workspace_id or current_workspace()
    rows = db.query(
        "SELECT id, workspace_id, weights_json, rates_json, inputs_hash, status, cards_count, created_by, is_test, "
        "created_at FROM selection_runs WHERE workspace_id = ? ORDER BY id DESC LIMIT ?",
        (ws, max(1, min(int(limit), 100))),
    )
    return [_run_row(row) for row in rows]


def _card_row(row: dict, ws: str) -> dict:
    product = db.query_one(
        "SELECT id, title, category_id, cost_cny, weight_g, dims_json, status, is_test, source_type, source_ref "
        "FROM products WHERE id = ? AND workspace_id = ?", (row["product_id"], ws)
    ) or {}
    scores = json.loads(row.pop("scores_json") or "{}")
    summary = scores.get("cost_summary") or {}
    items = json.loads(row.pop("costs_json") or "[]")
    row["cost"] = {"items": items, "summary": summary}
    row["dimensions"] = scores.get("dimensions") or []
    row["supplier"] = scores.get("supplier") or {}
    row["weights"] = scores.get("weights") or {}
    row["hard_gate"] = scores.get("hard_gate")
    row["reason"] = row.get("reason") or scores.get("reason") or ""
    row["blocked_reason"] = scores.get("blocked_reason") or ""
    row["data_quality"] = scores.get("data_quality") or {}
    row["engine_version"] = scores.get("engine_version") or ""
    row["disclaimer"] = scores.get("disclaimer") or ""
    row["product"] = {
        "id": product.get("id"), "title": product.get("title"), "category_id": product.get("category_id"),
        "status": product.get("status"), "is_test": bool(product.get("is_test")),
        "source_type": product.get("source_type"), "source_ref": product.get("source_ref"),
    }
    row["decision_label"] = {"worth": "值得做", "watch": "观察", "pass": "不做"}.get(row.get("decision"), row.get("decision"))
    row["conclusion"] = row["decision_label"]
    return row


def list_cards(run_id: int | None = None, workspace_id: str | None = None,
               product_id: int | None = None, limit: int = 200) -> list[dict]:
    ws = workspace_id or current_workspace()
    sql = ("SELECT id, workspace_id, run_id, product_id, offer_id, costs_json, break_even, market_price, "
           "suggested_price, scores_json, total, decision, reason, inputs_hash, created_at, updated_at, is_test "
           "FROM selection_cards WHERE workspace_id = ?")
    params: list = [ws]
    if run_id is not None:
        sql += " AND run_id = ?"
        params.append(int(run_id))
    if product_id is not None:
        sql += " AND product_id = ?"
        params.append(int(product_id))
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 500)))
    return [_card_row(dict(row), ws) for row in db.query(sql, params)]


def get_card(card_id: int, workspace_id: str | None = None) -> dict | None:
    ws = workspace_id or current_workspace()
    row = db.query_one(
        "SELECT id, workspace_id, run_id, product_id, offer_id, costs_json, break_even, market_price, "
        "suggested_price, scores_json, total, decision, reason, inputs_hash, created_at, updated_at, is_test "
        "FROM selection_cards WHERE id = ? AND workspace_id = ?", (card_id, ws)
    )
    return _card_row(dict(row), ws) if row else None


def latest_card_for_product(product_id: int, workspace_id: str | None = None) -> dict | None:
    ws = workspace_id or current_workspace()
    row = db.query_one(
        "SELECT id, workspace_id, run_id, product_id, offer_id, costs_json, break_even, market_price, "
        "suggested_price, scores_json, total, decision, reason, inputs_hash, created_at, updated_at, is_test "
        "FROM selection_cards WHERE workspace_id = ? AND product_id = ? ORDER BY id DESC LIMIT 1",
        (ws, product_id),
    )
    return _card_row(dict(row), ws) if row else None
