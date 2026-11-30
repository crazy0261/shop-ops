"""P1 · 货源与档案底座验收 15 条：关键字段、JSON、顺序、版权、迁移保真、导出。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import db, schema_v2
from core.errors import DBError
from modules.m0_core.exporter import write_csv


def _json(value):
    return json.dumps(value, ensure_ascii=False)


def _ts():
    return "2026-11-24T01:00:00+08:00"


def test_sourcing_offer_key_fields_are_columnized_and_json_text():
    db.execute(
        "INSERT INTO sourcing_offers (workspace_id, offer_id, title, price_ladder_json, moq, freight_json, created_at, updated_at) "
        "VALUES ('demo', 'O-1', '折叠收纳凳', ?, 2, ?, ?, ?)",
        (_json([{"min_qty": 2, "max_qty": 99, "price": "12.80"}]), _json({"first_kg": "8.00", "extra_kg": "3.00"}), _ts(), _ts()),
    )
    row = db.query_one("SELECT * FROM sourcing_offers WHERE offer_id='O-1'")
    assert row["moq"] == 2
    assert json.loads(row["price_ladder_json"])[0]["price"] == "12.80"
    assert json.loads(row["freight_json"])["first_kg"] == "8.00"


def test_sourcing_offer_duplicate_is_rejected_not_silently_overwritten():
    db.execute(
        "INSERT INTO sourcing_offers (workspace_id, offer_id, title, moq, created_at, updated_at) VALUES ('demo','O-2','A',2,?,?)",
        (_ts(), _ts()),
    )
    with pytest.raises(DBError):
        db.execute(
            "INSERT INTO sourcing_offers (workspace_id, offer_id, title, moq, created_at, updated_at) VALUES ('demo','O-2','B',3,?,?)",
            (_ts(), _ts()),
        )


def test_supplier_rating_breakdown_is_recorded_not_invented():
    breakdown = {"repeat": 80, "rating": 4.6, "ship48": 100, "moq": 80, "cross_dropship": 70}
    db.execute(
        "INSERT INTO suppliers (workspace_id, name, rating, rating_json, repeat_rate, ship_48h, dropship, cross_border, created_at, updated_at) "
        "VALUES ('demo','演示供应商',4.6,?,80,1,1,1,?,?)",
        (_json(breakdown), _ts(), _ts()),
    )
    row = db.query_one("SELECT * FROM suppliers WHERE name='演示供应商'")
    assert json.loads(row["rating_json"]) == breakdown
    assert row["supplier_score"] is None  # 没有实测总分就留空，不编造


def test_selection_card_cost_scores_break_even_decision():
    db.execute(
        "INSERT INTO selection_cards (workspace_id, run_id, product_id, costs_json, break_even, market_price, scores_json, total, decision, created_at, updated_at) "
        "VALUES ('demo',1,10,?, '8.01','9.99',?,82.5,'worth',?,?)",
        (_json({"purchase": "0.82", "first_leg": "1.27", "fulfillment": "3.60"}), _json({"margin": 45, "competition": 30, "content": 25}), _ts(), _ts()),
    )
    row = db.query_one("SELECT * FROM selection_cards WHERE product_id=10")
    assert row["break_even"] == "8.01"
    assert row["decision"] == "worth"
    assert json.loads(row["costs_json"])["purchase"] == "0.82"
    assert row["scores_json"] and row["total"] == 82.5


def test_selection_run_inputs_hash_is_stable_contract():
    a = db.execute(
        "INSERT INTO selection_runs (workspace_id, weights_json, rates_json, inputs_hash, created_at) VALUES ('demo','{}','{}','hash-1',?)",
        (_ts(),),
    )
    b = db.execute(
        "INSERT INTO selection_runs (workspace_id, weights_json, rates_json, inputs_hash, created_at) VALUES ('demo','{}','{}','hash-1',?)",
        (_ts(),),
    )
    assert a != b
    assert db.query_one("SELECT COUNT(*) AS n FROM selection_runs WHERE inputs_hash='hash-1'")["n"] == 2


def test_publish_plan_local_status_and_remote_evidence_are_separate():
    db.execute(
        "INSERT INTO publish_plans (workspace_id, content_type, platform, account_handle, caption, status, remote_status, evidence, evidence_json, created_at, updated_at) "
        "VALUES ('demo','photo','tiktok','demo_handle','demo caption','ready','verification_needed','截图已存','{\"shots\":[\"a.png\"]}',?,?)",
        (_ts(), _ts()),
    )
    row = db.query_one("SELECT * FROM publish_plans WHERE account_handle='demo_handle'")
    assert row["status"] == "ready"
    assert row["remote_status"] == "verification_needed"
    assert row["evidence"] == "截图已存"
    assert json.loads(row["evidence_json"])["shots"] == ["a.png"]


def test_production_stage_and_spec_json():
    db.execute(
        "INSERT INTO productions (workspace_id, product_id, stage, status, prompt_id, spec_json, created_at, updated_at) "
        "VALUES ('demo',10,'qc','running','P-1',?,?,?)",
        (_json({"shots": 15, "ratio": "9:16", "duration_s": 33}), _ts(), _ts()),
    )
    row = db.query_one("SELECT * FROM productions WHERE prompt_id='P-1'")
    assert row["stage"] == "qc"
    assert json.loads(row["spec_json"])["shots"] == 15


def test_image_set_assets_keep_ordinal_order_and_reject_duplicate_slot():
    set_id = db.execute(
        "INSERT INTO image_sets (workspace_id, product_id, hero_asset_id, status, source_item_ids_json, created_at, updated_at) "
        "VALUES ('demo',10,101,'qa_pending','[1,2]',?,?)",
        (_ts(), _ts()),
    )
    db.execute(
        "INSERT INTO image_set_assets (workspace_id, set_id, asset_id, ordinal, role, created_at) VALUES ('demo',?,101,0,'hero',?)",
        (set_id, _ts()),
    )
    db.execute(
        "INSERT INTO image_set_assets (workspace_id, set_id, asset_id, ordinal, role, created_at) VALUES ('demo',?,102,1,'detail',?)",
        (set_id, _ts()),
    )
    rows = db.query("SELECT asset_id, ordinal, role FROM image_set_assets WHERE set_id=? ORDER BY ordinal", (set_id,))
    assert [r["asset_id"] for r in rows] == [101, 102]
    with pytest.raises(DBError):
        db.execute(
            "INSERT INTO image_set_assets (workspace_id, set_id, asset_id, ordinal, role, created_at) VALUES ('demo',?,103,1,'extra',?)",
            (set_id, _ts()),
        )


def test_reference_item_phash_and_rights_status_and_snapshots_append():
    item_id = db.execute(
        "INSERT INTO reference_items (workspace_id, post_id, post_url, account_handle, media_type, phash, rights_status, copyright_status, created_at, updated_at) "
        "VALUES ('demo','IG-1','https://example.com/p/1','ref_account','carousel','abc123','unknown','unknown',?,?)",
        (_ts(), _ts()),
    )
    assert db.query_one("SELECT * FROM reference_items WHERE post_id='IG-1'")["phash"] == "abc123"
    for i in (1, 2):
        db.execute(
            "INSERT INTO reference_snapshots (workspace_id, item_id, like_count, captured_at, created_at) VALUES ('demo',?,?,?,?)",
            (item_id, 100 + i, _ts(), _ts()),
        )
    assert db.query_one("SELECT COUNT(*) AS n FROM reference_snapshots WHERE item_id=?", (item_id,))["n"] == 2


def test_product_images_and_variants_have_role_order_and_sku():
    db.execute(
        "INSERT INTO product_images (workspace_id, product_id, role, local_path, width, height, sha256, sort, created_at) "
        "VALUES ('demo',10,'main','media/p10/main.jpg',800,800,'sha-main',0,?)",
        (_ts(),),
    )
    db.execute(
        "INSERT INTO product_images (workspace_id, product_id, role, local_path, width, height, sha256, sort, created_at) "
        "VALUES ('demo',10,'detail','media/p10/detail.jpg',800,800,'sha-detail',1,?)",
        (_ts(),),
    )
    db.execute(
        "INSERT INTO product_variants (workspace_id, product_id, variant_name, merchant_sku, stock, price, promo_price, position, created_at) "
        "VALUES ('demo',10,'原色','SKU-1',12,'19.99','17.99',0,?)",
        (_ts(),),
    )
    imgs = db.query("SELECT role, sort FROM product_images WHERE product_id=10 ORDER BY sort")
    assert [i["role"] for i in imgs] == ["main", "detail"]
    variant = db.query_one("SELECT * FROM product_variants WHERE merchant_sku='SKU-1'")
    assert variant["stock"] == 12 and variant["price"] == "19.99"


def test_product_field_unit_and_updated_by_are_visible():
    db.execute(
        "INSERT INTO product_fields (workspace_id, product_id, key, value, unit, source, confidence, updated_by, updated_at) "
        "VALUES ('demo',10,'weight_g','680','g','manual',1.0,'operator',?)",
        (_ts(),),
    )
    row = db.query_one("SELECT * FROM product_fields WHERE product_id=10 AND key='weight_g'")
    assert row["unit"] == "g" and row["updated_by"] == "operator" and row["source"] == "manual"


def test_new_rows_default_is_test_1():
    cases = {
        "sourcing_offers": (
            "INSERT INTO sourcing_offers (workspace_id, offer_id, title, created_at, updated_at) VALUES ('demo','D-1','演示',?,?)",
            (_ts(), _ts()),
        ),
        "selection_cards": (
            "INSERT INTO selection_cards (workspace_id, run_id, product_id, decision, created_at, updated_at) VALUES ('demo',1,1,'watch',?,?)",
            (_ts(), _ts()),
        ),
        "publish_plans": (
            "INSERT INTO publish_plans (workspace_id, content_type, account_handle, created_at, updated_at) VALUES ('demo','photo','demo',?,?)",
            (_ts(), _ts()),
        ),
        "productions": (
            "INSERT INTO productions (workspace_id, product_id, created_at, updated_at) VALUES ('demo',1,?,?)",
            (_ts(), _ts()),
        ),
        "image_sets": (
            "INSERT INTO image_sets (workspace_id, product_id, created_at, updated_at) VALUES ('demo',1,?,?)",
            (_ts(), _ts()),
        ),
        "reference_items": (
            "INSERT INTO reference_items (workspace_id, post_id, created_at, updated_at) VALUES ('demo','D-2',?,?)",
            (_ts(), _ts()),
        ),
    }
    for table, (sql, params) in cases.items():
        db.execute(sql, params)
        row = db.query_one(f"SELECT is_test FROM {table} ORDER BY id DESC LIMIT 1")
        assert row["is_test"] == 1, table


def test_legacy_rows_survive_two_migrations(tmp_path):
    path = tmp_path / "legacy2.db"
    conn = sqlite3.connect(path)
    try:
        from core import db as legacy_db
        for ddl in legacy_db.DDL:
            conn.execute(ddl)
        conn.execute("INSERT INTO workspaces (id,name,created_at,is_test) VALUES ('demo','演示','2026-01-01',1)")
        conn.commit()
        schema_v2.apply(conn, path, backup=False)
        schema_v2.apply(conn, path, backup=False)
        assert conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 1
        assert conn.execute("PRAGMA user_version").fetchone()[0] >= 2
    finally:
        conn.close()


def test_csv_export_bom_and_formula_injection():
    info = write_csv("p1字段", [("值", "v")], [{"v": "=cmd|' /C calc'!A0"}])
    from config import settings
    raw = (settings.EXPORT_DIR / info["name"]).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    assert "'=cmd" in text


def test_hundred_demo_sourcing_rows_are_is_test():
    for i in range(100):
        db.execute(
            "INSERT INTO sourcing_offers (workspace_id, offer_id, title, moq, created_at, updated_at) VALUES ('demo',?,?,2,?,?)",
            (f"DEMO-{i:03d}", f"演示货盘 {i}", _ts(), _ts()),
        )
    row = db.query_one("SELECT COUNT(*) AS n, SUM(is_test) AS t FROM sourcing_offers")
    assert row["n"] == 100 and row["t"] == 100
