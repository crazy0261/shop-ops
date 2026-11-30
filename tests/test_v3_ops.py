"""v3 运营层验收：资料包成对扫描只认同主干、目录越界拒绝、轮次无快照不假装可对比。"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from config import settings
from core.errors import BadRequest
from modules.m11_ops.api import _compare_rounds, _import_base, _scan_import_folder
from modules.m1_sourcing.openapi1688 import normalize_search_item

SEARCH_SAMPLE = {
    "offerId": "680001234567",
    "subject": "折叠椅 户外便携 承重 150kg",
    "offerImage": {"imageUrl": "https://cbu01.alicdn.com/img/ibank/demo.jpg"},
    "offerPrice": {"consignPrice": 12.5, "price": 18.8},
    "quantityBegin": 2,
    "amount": 3200,
    "companyInfo": {
        "companyName": "义乌市某某户外用品厂",
        "province": "浙江",
        "city": "金华",
        "userId": "220123",
        "shopRepurchaseRate": 0.31,
        "compositeScore": 4.6,
    },
    "offerIdentities": [{"name": "48小时发货"}, {"name": "一件代发"}],
}


def test_import_base_rejects_path_outside_data():
    with pytest.raises(BadRequest):
        _import_base(str(Path(settings.DATA_DIR).parent))


def test_import_scan_pairs_image_and_information():
    root = Path(settings.DATA_DIR) / "import_inbox"
    root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".v3_import_test_", dir=str(Path(settings.DATA_DIR))))
    try:
        (tmp / "demo_pair.jpg").write_bytes(b"\xff\xd8\xff")
        (tmp / "demo_pair.csv").write_text("title,cost\nx,1\n", encoding="utf-8")
        (tmp / "image_only.png").write_bytes(b"\x89PNG")
        (tmp / "info_only.pdf").write_bytes(b"%PDF-1.4")
        scan = _scan_import_folder(str(tmp.relative_to(Path(settings.DATA_DIR))))
        by_stem = {g["stem"]: g for g in scan["groups"]}
        assert by_stem["demo_pair"]["status"] == "ready"
        assert by_stem["demo_pair"]["images"][0]["name"] == "demo_pair.jpg"
        assert by_stem["demo_pair"]["infos"][0]["name"] == "demo_pair.csv"
        assert by_stem["image_only"]["status"] == "image_only"
        assert by_stem["info_only"]["status"] == "info_only"
        assert scan["ready"] == 1 and scan["total"] == 3
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_round_compare_without_snapshot_is_unavailable():
    result = _compare_rounds("no_such_workspace", {"round_no": 1}, {"round_no": 2})
    assert result["available"] is False
    assert "无法对比" in result["note"]


def test_1688_search_result_normalization():
    row = normalize_search_item(SEARCH_SAMPLE)
    assert row["offer_id"] == "680001234567"
    assert row["title"].startswith("折叠椅")
    assert row["price_min"] == "12.50"
    assert row["price_max"] == "18.80"
    assert row["moq"] == 2
    assert row["stock"] == 3200
    assert row["supplier_name"] == "义乌市某某户外用品厂"
    assert row["ship_from"] == "浙江金华"
    assert row["rating"] == 4.6
    assert "48小时发货" in row["tags"]
    assert row["detail_url"].endswith("/680001234567.html")


def test_1688_open_offer_id_is_not_mistaken_for_offer_id():
    row = normalize_search_item({"openOfferId": "open-encrypted-ref", "subject": "只返回 openOfferId"})
    assert row["offer_id"] is None
    assert row["open_offer_id"] == "open-encrypted-ref"
    assert row["display_id"] == "open-encrypted-ref"
    assert row["detail_url"] is None


def test_1688_search_without_credentials_returns_empty_not_fake(client, monkeypatch):
    import modules.m11_ops.api as ops_api

    monkeypatch.setattr(type(ops_api.ali1688), "configured", property(lambda self: False))
    resp = client.get("/api/v1/ops/offer_search?q=折叠椅")
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["ok"] is True
    assert body["data"]["configured"] is False
    assert body["data"]["items"] == []
    assert "不会用演示商品" in body["data"]["note"]


def test_1688_pool_add_persists_search_item(client, monkeypatch):
    import modules.m11_ops.api as ops_api

    monkeypatch.setattr(type(ops_api.ali1688), "configured", property(lambda self: True))
    resp = client.post("/api/v1/ops/offer_pool_add", json={"items": [normalize_search_item(SEARCH_SAMPLE)]})
    body = resp.get_json()
    assert resp.status_code == 200 and body["ok"] is True, body
    summary = body["data"]["summary"]
    assert summary["created"] == 1
    from core import db
    offer = db.query_one("SELECT offer_id, source_mode, is_test, title FROM sourcing_offers WHERE offer_id = ?", ("680001234567",))
    assert offer and offer["source_mode"] == "openapi_search"
    assert offer["is_test"] == 0


def test_favorites_snapshot_imports_and_reports_status(client):
    """收藏页 JSON 可导入；状态只读本机快照，不把收藏伪装成实时接口。"""
    payload = {
        "items": [
            {
                "offer_id": "690001234567",
                "title": "收藏页测试商品",
                "price": "18.80",
                "image": "https://cbu01.alicdn.com/img/ibank/favorite_test.jpg",
                "detail_url": "https://detail.1688.com/offer/690001234567.html",
            }
        ],
        "invalid_count": 0,
        "source": "收藏页测试快照",
    }
    resp = client.post("/api/v1/ops/favorites_import", json=payload)
    body = resp.get_json()
    assert resp.status_code == 200 and body["ok"] is True, body
    assert body["data"]["imported"] == 1
    assert body["data"]["summary"]["created"] == 1

    from core import db
    offer = db.query_one(
        "SELECT offer_id, title, price_min, source_mode, is_test FROM sourcing_offers WHERE offer_id = ?",
        ("690001234567",),
    )
    assert offer["title"] == "收藏页测试商品"
    assert offer["price_min"] == "18.80"
    assert offer["source_mode"] == "openapi_search"
    assert offer["is_test"] == 0

    status = client.get("/api/v1/ops/favorites_status").get_json()["data"]
    assert status["available"] is True
    assert status["count"] == 1
    assert status["current_pool_count"] == 1
    assert status["download_url"] == "/api/v1/ops/favorites_snapshot"
    assert "不调用官方收藏接口" in status["note"]


def test_1688_search_builds_official_path_and_signature(monkeypatch):
    from modules.m1_sourcing.openapi1688 import client as ali

    captured = {}

    class FakeResponse:
        status_code = 200
        def json(self):
            return {"result": {"result": [SEARCH_SAMPLE]}, "total": 1}

    def fake_post(url, data=None, timeout=None):
        captured.update({"url": url, "data": data, "timeout": timeout})
        return FakeResponse()

    monkeypatch.setattr(ali, "app_key", "test-app-key")
    monkeypatch.setattr(ali, "app_secret", "test-app-secret")
    monkeypatch.setattr(ali, "access_token", "test-token")
    monkeypatch.setattr(type(ali), "configured", property(lambda self: True))
    monkeypatch.setattr("requests.post", fake_post)

    result = ali.search_products("折叠椅", page=2, page_size=20, filters=["isOnePsale"])
    assert "/param2/1/com.alibaba.fenxiao/product.keywords.search/test-app-key" in captured["url"]
    sent = json.loads(captured["data"]["param"])
    assert sent["keywords"] == "折叠椅"
    assert sent["pageNum"] == "2"
    assert sent["pageSize"] == "20"
    assert sent["filter"] == ["isOnePsale"]
    assert len(captured["data"]["_aop_signature"]) == 40
    assert result["total"] == 1
    assert result["items"][0]["offer_id"] == "680001234567"


def test_1688_signature_includes_url_path_official_vector():
    from modules.m1_sourcing.openapi1688 import sign

    assert sign({"b": "2", "a": "1"}, "test123", "param2/1/system/currentTime/1000000") == "33E54F4F7B989E3E0E912D3FBD2F1A03CA7CCE88"


def test_1688_detail_availability_is_explicit(monkeypatch):
    from config import settings
    from modules.m1_sourcing.openapi1688 import client as ali

    monkeypatch.setattr(type(ali), "configured", property(lambda self: True))
    monkeypatch.setattr(settings, "ALI1688_DETAIL_AVAILABLE", False)
    caps = ali.status()["capabilities"]
    assert caps["product_detail_available"] is False
    assert "ACL" in caps["product_detail_reason"]

    monkeypatch.setattr(settings, "ALI1688_DETAIL_AVAILABLE", True)
    assert ali.status()["capabilities"]["product_detail_available"] is True


def test_1688_search_reads_page_info_total(monkeypatch):
    from modules.m1_sourcing.openapi1688 import client as ali

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"result": {"result": [SEARCH_SAMPLE], "pageInfo": {"totalRecords": 119}}}

    monkeypatch.setattr(ali, "app_key", "test-app-key")
    monkeypatch.setattr(ali, "app_secret", "test-app-secret")
    monkeypatch.setattr(ali, "access_token", "test-token")
    monkeypatch.setattr(type(ali), "configured", property(lambda self: True))
    monkeypatch.setattr("requests.post", lambda *args, **kwargs: FakeResponse())

    result = ali.search_products("收纳盒", page=1, page_size=24)
    assert result["total"] == 119
    assert result["has_more"] is True
    assert result["page_size"] == 24


def test_1688_api_catalog_matches_verified_solution():
    from modules.m11_ops.ali1688_catalog import catalog

    data = catalog()
    assert data["summary"] == {"total": 40, "read": 22, "write": 18, "messages": 23, "groups": 6, "scenes": 6}
    assert data["account"]["account_name"] == ""
    assert data["account"]["account_type"] == ""
    assert data["account"]["app_key"] == ""
    assert "没有“查询收藏列表”" in data["favorites"]["body"]
    assert all(group["count"] == len(group["items"]) for group in data["groups"])


def test_1688_workbench_covers_all_apis_and_has_business_forms():
    from modules.m11_ops.ali1688_catalog import catalog

    data = catalog()
    ops = [op for scene in data["workbench"] for group in scene["groups"] for op in group["ops"]]
    assert len(ops) == 40
    assert len({op["api"] for op in ops}) == 40
    assert {op["api"] for op in ops} == {
        row["name"] for group in data["groups"] for row in group["items"]
    }
    assert all(scene["count"] == sum(len(group["ops"]) for group in scene["groups"]) for scene in data["workbench"])
    assert all(op["doc_url"].startswith("https://open.1688.com/api/") for op in ops)
    order_list = next(op for op in ops if op["api"] == "alibaba.trade.getBuyerOrderList")
    assert [field["key"] for field in order_list["fields"]] == ["page", "pageSize"]
    create_order = next(op for op in ops if op["api"] == "alibaba.trade.fastCreateOrder")
    keys = {field["key"] for field in create_order["fields"]}
    assert {"flow", "address.fullName", "address.mobile", "cargo.offerId", "cargo.quantity"} <= keys
    assert create_order["builder"] == "order"
    voucher = next(op for op in ops if op["api"] == "alibaba.trade.uploadRefundVoucher")
    assert voucher["requires_file"] is True


def test_1688_api_catalog_endpoint_returns_account_and_boundary(client):
    res = client.get("/api/v1/ops/ali1688_capabilities")
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    data = body["data"]
    assert data["summary"]["total"] == 40
    assert data["account"]["account_name"] == ""
    assert data["favorites"]["available"] is False
    assert data["runtime"]["app_key"]  # 未配置显示「(未配置)」，配置后显示打码值


def test_1688_api_write_requires_manual_confirmation(client):
    res = client.post("/api/v1/ops/ali1688_api_call", json={
        "api_name": "alibaba.trade.fastCreateOrder",
        "params": {},
        "confirm": False,
    })
    body = res.get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "E_OPS_WRITE_CONFIRM"


def test_1688_api_read_call_uses_catalog_path_and_is_no_auto_side_effect(client, monkeypatch):
    from modules.m11_ops.api import ali1688

    captured = {}

    def fake_call(path, params, method="GET"):
        captured.update({"path": path, "params": params, "method": method})
        return {"ok": True, "data": {"totalRecord": 2}, "raw": {"totalRecord": 2}}

    monkeypatch.setattr(ali1688, "call", fake_call)
    monkeypatch.setattr(type(ali1688), "configured", property(lambda self: True))
    res = client.post("/api/v1/ops/ali1688_api_call", json={
        "api_name": "alibaba.trade.getBuyerOrderList",
        "params": {"page": 1, "pageSize": 20},
    })
    body = res.get_json()
    assert body["ok"] is True
    assert body["meta"]["no_auto_side_effect"] is True
    assert captured["path"] == "com.alibaba.trade/alibaba.trade.getBuyerOrderList"
    assert captured["method"] == "POST"
    assert captured["params"] == {"page": 1, "pageSize": 20}
