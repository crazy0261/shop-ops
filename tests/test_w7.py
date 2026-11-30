"""W7 图文工作台验收：5 模板 / 缺字段报缺 / 六项 QA / 导出 / 替换式改图。"""

from __future__ import annotations

import csv
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import db, guard
from core.errors import BadRequest
from modules.m4_image import schema, service, templates


@pytest.fixture(autouse=True)
def clean_m4(clean_state):
    schema.ensure()
    for table in ("m4_image_plans", "m4_image_qa"):
        db.execute(f"DELETE FROM {table}")
    yield


@pytest.fixture()
def demo() -> SimpleNamespace:
    result = service.seed_demo()
    p1 = result["created"][0]["product_id"]
    p2 = result["created"][1]["product_id"]
    return SimpleNamespace(result=result, p1=p1, p2=p2)


def test_seed_demo_only_is_test_and_fields_from_product_fields(demo):
    assert len(demo.result["created"]) == 2
    assert demo.result["is_test"] == 1
    products = service.list_products()
    assert [p["id"] for p in products] == [demo.p1, demo.p2]
    assert all(p["is_test"] for p in products)
    assert products[0]["completeness"] == 100 and products[0]["missing"] == []
    assert {m["field"] for m in products[1]["missing"]} == {"dimension", "material"}

    detail = service.product_detail(demo.p1)
    db_fields = {r["key"]: r["value"] for r in db.query(
        "SELECT key, value FROM product_fields WHERE workspace_id = ? AND product_id = ?",
        (service._ws(), demo.p1),
    )}
    for row in detail["fields"]:
        assert row["value"] == db_fields[row["key"]], "字段必须逐字来自 product_fields，不许改写/补值"
    assert "【演示】" in detail["product"]["title"]


def test_plan_five_templates_and_prompt_gate(demo):
    for platform, height in (("1:1", 1080), ("9:16", 1920)):
        plan = service.plan_group(demo.p1, platform)
        assert len(plan["plans"]) == 5
        assert all(p["status"] == "planned" for p in plan["plans"])
        for item in plan["plans"]:
            assert item["guard"]["pass"] is True
            assert guard.check("image_prompt", {"prompt": item["prompt"]})["pass"] is True
            assert item["width"] == 1080 and item["height"] == height
        compare = next(p for p in plan["plans"] if p["template_key"] == "compare")
        low = compare["prompt"].lower()
        assert "before" not in low and "after" not in low and "对比图" not in compare["prompt"]
        assert "two variants" in low


def test_plan_blocks_missing_fields_without_fake_values(demo):
    plan = service.plan_group(demo.p2, "1:1")
    by_key = {p["template_key"]: p for p in plan["plans"]}
    assert by_key["main"]["status"] == "planned"
    for key in ("scene", "detail", "size", "compare"):
        assert by_key[key]["status"] == "blocked"
        assert by_key[key]["prompt"] == "", "缺字段的图位不许先写提示词再补参数"
    assert {g["field"] for g in by_key["scene"]["gaps"]} == {"dimension"}
    assert {g["field"] for g in by_key["detail"]["gaps"]} == {"material"}
    assert {g["field"] for g in by_key["compare"]["gaps"]} == {"dimension", "capacity"}
    for key in ("scene", "size", "compare"):
        assert "60 × 40" not in by_key[key]["prompt"]


def test_generate_writes_assets_lineage_and_event(demo):
    group = service.generate_group(demo.p1, "1:1")
    assert group["created"] is True
    assert len(group["asset_ids"]) == 5
    assert group["mock"] is True
    assets = service.list_assets(demo.p1)
    assert len(assets) == 5
    assert all(a["origin"] == "generated" for a in assets)
    lineage = db.query("SELECT op, COUNT(*) AS n FROM asset_lineage GROUP BY op")
    assert {(r["op"], r["n"]) for r in lineage} == {("gen", 5)}
    event = db.query_one(
        "SELECT COUNT(*) AS n FROM events WHERE workspace_id = ? AND type = 'm4.group.generated'",
        (service._ws(),),
    )
    assert event["n"] == 1
    item = db.query_one("SELECT * FROM content_items WHERE id = ?", (group["content_item_id"],))
    assert item["status"] == "draft" and item["ai_disclosed"] == 1 and item["type"] == "imagery"


def test_partial_qa_keeps_group_draft(demo):
    group = service.generate_group(demo.p1, "1:1")
    out = service.qa_asset(group["asset_ids"][0], {k: True for k, _ in service.QA_CHECKS}, "验收员-01")
    assert out["passed"] is True
    assert out["group_status"] == "draft", "只过 1 张不能把图组转 ready"
    detail = service.group_detail(group["content_item_id"])
    assert detail["content_item"]["status"] == "draft"
    assert detail["assets"][0]["qa"]["passed"] is True


def test_qa_requires_all_six_and_reviewer(demo):
    group = service.generate_group(demo.p1, "1:1")
    aid = group["asset_ids"][0]
    with pytest.raises(BadRequest) as exc:
        service.qa_asset(aid, {"composition": True}, "验收员")
    assert exc.value.code == "E_M4_QA_MISSING"
    with pytest.raises(BadRequest) as exc2:
        service.qa_asset(aid, {k: True for k, _ in service.QA_CHECKS}, "  ")
    assert exc2.value.code == "E_M4_QA_REVIEWER"


def test_full_qa_turns_group_ready_and_exports_split_missing(demo):
    group = service.generate_group(demo.p1, "1:1")
    for aid in group["asset_ids"]:
        out = service.qa_asset(aid, {k: True for k, _ in service.QA_CHECKS}, "验收员-01", "演示图无实物")
        assert out["passed"] is True
    assert out["group_status"] == "ready"
    exported = service.export_group(group["content_item_id"])
    out_dir = Path(exported["dir"])
    assert out_dir.name == str(demo.p1) and "exports" in str(out_dir)
    assert exported["copied"] == [] and len(exported["missing"]) == 5, "mock 图不能冒充成品"
    rows = list(csv.reader((out_dir / f"图组清单_p{demo.p1}.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 6 and rows[0][0] == "序号"
    assert any("数据缺失" in cell for row in rows for cell in row)
    prompts = list(csv.reader((out_dir / f"提示词书_p{demo.p1}.csv").open(encoding="utf-8-sig")))
    assert len(prompts) == 6, "5 个图位都要进提示词书"


def test_edit_requires_local_parent_region_and_strict_replacement(demo):
    base_id = demo.result["base_asset_id"]
    with pytest.raises(BadRequest) as exc:
        service.edit_asset(base_id, "", "change background")
    assert exc.value.code == "E_M4_REGION"
    with pytest.raises(BadRequest) as exc2:
        service.edit_asset(base_id, "whole image", "redesign the whole product photo")
    assert exc2.value.code == "E_M4_NOT_STRICT"
    out = service.edit_asset(base_id, "只替换背景为浅灰", "replace the background with light grey")
    assert out["pass"] is True and out["generated"] is True
    lineage = db.query_one(
        "SELECT * FROM asset_lineage WHERE asset_id = ? AND op = 'replace'", (out["asset_id"],)
    )
    assert lineage and lineage["parent_asset_id"] == base_id


def test_asset_file_serves_base_but_not_mock(client, demo):
    base_id = demo.result["base_asset_id"]
    resp = client.get(f"/api/v1/m4/asset_file?id={base_id}")
    assert resp.status_code == 200 and resp.mimetype == "image/png"
    group = service.generate_group(demo.p1, "1:1")
    bad = client.get(f"/api/v1/m4/asset_file?id={group['asset_ids'][0]}")
    assert bad.status_code == 400 and bad.get_json()["error"]["code"] == "E_M4_NO_FILE"


def test_api_plan_and_workspace_header(client, demo):
    resp = client.post("/api/v1/m4/plan", json={"product_id": demo.p1, "platform": "1:1"})
    body = resp.get_json()
    assert resp.status_code == 200 and body["ok"] is True
    assert len(body["data"]["plans"]) == 5
    bad = client.get("/api/v1/m4/products", headers={"X-Workspace-Id": "bad id!"})
    assert bad.status_code == 400 and bad.get_json()["error"]["code"] == "E_WORKSPACE_BAD_ID"


def test_templates_describe_covers_five_and_required_fields():
    desc = templates.describe()
    assert [t["key"] for t in desc] == ["main", "scene", "detail", "size", "compare"]
    assert all(t["required"] is not None for t in desc)
    assert len({t["seq"] for t in desc}) == 5
