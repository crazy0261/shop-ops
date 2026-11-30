"""W5 v2 验收：参考表、六项成本、硬规则、供应商独立评分、18 列导出。"""

from __future__ import annotations

import json
import uuid

import pytest

from core import db, workspace
from modules.m2_product.selection import demo_seed


@pytest.fixture()
def seeded():
    ws = "w5v2_" + uuid.uuid4().hex[:10]
    workspace.ensure_workspace(ws, "W5 v2 测试", is_test=True)
    for table in ("selection_cards", "selection_runs", "m2_market_inputs", "m2_selection_runs"):
        db.execute(f"DELETE FROM {table} WHERE workspace_id = ?", (ws,))
    demo_seed.seed(ws, reset=True, images=False)
    yield ws
    db.execute("DELETE FROM selection_cards WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM selection_runs WHERE workspace_id = ?", (ws,))
    db.execute("DELETE FROM m2_market_inputs WHERE workspace_id = ?", (ws,))


def _batch(client, ws):
    resp = client.post(f"/api/v1/m3/selection_batch?workspace_id={ws}", json={})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["ok"], body
    return body["data"]


def test_weights_and_costs_persist_in_reference_tables(client, seeded):
    data = _batch(client, seeded)
    assert data["product_count"] == 20
    run = db.query_one("SELECT * FROM selection_runs WHERE id = ?", (data["run_id"],))
    assert json.loads(run["weights_json"]) == {"margin": 45, "competition": 30, "content": 25}
    assert run["cards_count"] == 20
    card = db.query_one("SELECT * FROM selection_cards WHERE run_id = ? ORDER BY id LIMIT 1", (data["run_id"],))
    costs = json.loads(card["costs_json"])
    assert [x["key"] for x in costs] == ["purchase", "first_leg", "last_mile", "commission", "ad", "return"]
    for item in costs:
        assert item["source"]
        assert "estimated" in item
        assert item["formula"]


def test_same_inputs_same_hash(client, seeded):
    first = _batch(client, seeded)
    second = _batch(client, seeded)
    assert first["inputs_hash"] == second["inputs_hash"]
    first_cards = {r["product_id"]: r["inputs_hash"] for r in first["ranking"]}
    second_cards = {r["product_id"]: r["inputs_hash"] for r in second["ranking"]}
    assert first_cards == second_cards


def test_missing_cost_has_no_score_and_blocked_reason(client, seeded):
    pid = db.query_one("SELECT id FROM products WHERE workspace_id = ? AND cost_cny IS NULL", (seeded,))["id"]
    data = _batch(client, seeded)
    row = next(x for x in data["ranking"] if x["product_id"] == pid)
    assert row["total"] is None
    assert "cost_cny" in row["blocked_reason"]
    assert row["decision"] in {"watch", "pass"}


def test_missing_market_caps_watch(client, seeded):
    pid = db.query_one("SELECT id FROM products WHERE workspace_id = ? AND cost_cny IS NOT NULL", (seeded,))["id"]
    db.execute("DELETE FROM m2_market_inputs WHERE workspace_id = ? AND product_id = ? AND key = 'market_price'",
               (seeded, pid))
    data = _batch(client, seeded)
    row = next(x for x in data["ranking"] if x["product_id"] == pid)
    assert row["total"] is None
    assert row["decision"] == "watch"
    assert "market_price" in row["blocked_reason"]


def test_decisions_are_only_three_codes_and_hard_gate(client, seeded):
    data = _batch(client, seeded)
    assert set(data["counts"]) == {"worth", "watch", "pass"}
    assert all(x["decision"] in {"worth", "watch", "pass"} for x in data["ranking"])
    gate_rows = [x for x in data["ranking"] if x["hard_gate"]]
    assert gate_rows
    assert all(x["decision"] == "pass" for x in gate_rows)


def test_supplier_scores_are_separate_in_scores_json(client, seeded):
    data = _batch(client, seeded)
    card = db.query_one("SELECT scores_json FROM selection_cards WHERE run_id = ? ORDER BY id LIMIT 1", (data["run_id"],))
    scores = json.loads(card["scores_json"])
    supplier = scores["supplier"]
    assert supplier["total"] is not None
    assert len(supplier["items"]) == 5
    assert [x["key"] for x in supplier["items"]] == ["repeat_rate", "rating", "ship_48h", "moq", "cross_border"]
    assert supplier["total"] == round(sum(x["score"] * x["weight"] for x in supplier["items"]) / 100, 1)


def test_csv_has_18_columns(client, seeded):
    data = _batch(client, seeded)
    resp = client.get(f"/api/v1/m3/selection_export?workspace_id={seeded}&run_id={data['run_id']}")
    assert resp.status_code == 200
    body = resp.get_json()["data"]
    assert body["rows"] == 20
    assert len(body["columns"]) >= 18


def test_empty_workspace_reports_gap_not_fake(client):
    ws = "w5empty_" + uuid.uuid4().hex[:8]
    workspace.ensure_workspace(ws, "空工作区", is_test=True)
    resp = client.get(f"/api/v1/m3/selection_overview?workspace_id={ws}")
    body = resp.get_json()["data"]
    assert body["products_total"] == 0
    assert body["gap_to_20"]["real"] == 20
    resp = client.post(f"/api/v1/m3/selection_batch?workspace_id={ws}", json={})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "E_NO_PRODUCTS"
