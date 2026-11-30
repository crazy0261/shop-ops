"""W10 资金与算账验收：沙箱只读、利润表口径、30 笔对账、历史汇率、成本卡批次。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import db
from core.errors import AppError
from modules.m7_finance import ledger
from modules.m8_insight import report as m8_report


@pytest.fixture(autouse=True)
def clean_finance_tables():
    ledger.ensure_schema()
    m8_report.ensure_schema()
    for table in (
        "m7_cost_cards", "m7_fx_rates", "m7_settlements", "m7_recon_runs",
        "m8_reports", "m8_data_gaps", "finance_accounts", "finance_entries", "metrics_daily",
        "products", "stores", "accounts",
    ):
        db.execute(f"DELETE FROM {table}")
    yield


def _seed_all():
    ledger.seed_demo("demo")
    m8_report.seed_demo("demo")


def test_sandbox_is_readonly_and_has_no_withdraw_or_pay():
    ledger.seed_demo("demo")
    status = ledger.status("demo")
    assert status["mode"] == "sandbox"
    assert status["counts"]["settlements"] == 30
    assert status["counts"]["cost_cards"] == 6
    adapter = ledger.WorldFirstSandbox("demo")
    for name in ("withdraw", "payout", "pay", "transfer", "change_password"):
        assert not hasattr(adapter, name), f"沙箱不该有 {name}"
    assert "withdraw" in adapter.forbidden_operations()
    bal = adapter.inquiryBalance()
    assert bal["balances"] and bal["note"].startswith("沙箱")
    quota = adapter.inquiryAvailableQuota()
    assert quota["available_quota"] == "5000.00"


def test_pnl_reconciles_with_settlements_and_never_counts_ad_gmv_as_revenue():
    _seed_all()
    pnl = ledger.pnl("demo", "month")
    settlements = db.query(
        "SELECT gross, fee, net FROM m7_settlements WHERE workspace_id='demo' "
        "AND settlement_date BETWEEN ? AND ?", (pnl["from"], pnl["to"]),
    )
    assert Decimal(pnl["revenue"]["gross_usd"]) == sum(Decimal(row["gross"]) for row in settlements)
    assert Decimal(pnl["platform_fee_cny"]) > 0
    profit = (Decimal(pnl["revenue"]["cny"]) - Decimal(pnl["cost"]["cogs_cny"])
              - Decimal(pnl["platform_fee_cny"]) - Decimal(pnl["ad_spend_cny"]) - Decimal(pnl["refund_cny"]))
    assert Decimal(pnl["profit_cny"]) == profit.quantize(Decimal("0.01"))
    assert pnl["gmv_max"]["label"] == "GMV Max 归因含自然单，非纯付费 ROAS"
    assert pnl["gmv_max"]["counted_in_revenue"] is False
    assert "自然单" in pnl["gmv_max"]["note"]
    assert pnl["metrics"]["ad_gmv_attributed"] != pnl["revenue"]["cny"]


def test_reconciliation_30_items_match_rate_and_each_difference_explained():
    _seed_all()
    result = ledger.reconciliation("demo", 30)
    assert result["total"] == 30
    assert result["matched"] == 29
    assert Decimal(result["match_rate_value"]) >= Decimal("0.95")
    assert result["passed"] is True
    assert result["difference_count"] == 2
    kinds = {diff["kind"] for diff in result["differences"]}
    assert kinds == {"fee_diff", "missing_in_ledger"}
    for diff in result["differences"]:
        assert diff["reason"] and diff["advice"] and diff["statement_no"]


def test_historical_fx_missing_blocks_pnl_and_never_uses_current_rate():
    ledger.seed_demo("demo")
    missing = db.query_one(
        "SELECT * FROM m7_settlements WHERE workspace_id='demo' ORDER BY settlement_date LIMIT 1 OFFSET 12"
    )
    # 这笔结算故意没有万里汇入账流水，所以只能查发生日汇率表
    entry = db.query_one(
        "SELECT id FROM finance_entries WHERE workspace_id='demo' AND ref_type='settlement' AND ref_id=?",
        (missing["statement_no"],),
    )
    assert entry is None
    day = missing["settlement_date"]
    db.execute("DELETE FROM m7_fx_rates WHERE workspace_id='demo' AND currency='USD' AND rate_date=?", (day,))
    with pytest.raises(AppError) as exc:
        ledger.pnl("demo", "month")
    assert exc.value.code == "E_FX_MISSING"
    assert "禁止用今天" in exc.value.hint
    ledger.upsert_fx_rate("demo", {"currency": "USD", "rate_date": day, "rate_to_cny": "7.12"})
    assert ledger.pnl("demo", "month")["profit_cny"]


def test_cost_card_batch_traceability_and_landed_cost():
    ledger.seed_demo("demo")
    product = db.query_one("SELECT * FROM products WHERE workspace_id='demo' ORDER BY id LIMIT 1")
    card = ledger.upsert_cost_card("demo", {
        "product_id": product["id"], "batch_no": "B2026-12-C", "effective_date": date.today().isoformat(),
        "list_price_usd": "36.99", "unit_cost_cny": "40.00", "first_leg_cny": "7.00",
        "packaging_cny": "3.00", "platform_fee_rate": "0.09", "ad_alloc_cny": "6.00",
        "return_loss_rate": "0.03",
    })
    assert card["landed_cost_cny"] == "50.00"
    latest = ledger._latest_cost_card("demo", product["id"], date.today())
    assert latest["batch_no"] == "B2026-12-C"
    rows = ledger.list_cost_cards("demo")
    assert any(row["batch_no"] == "B2026-12-C" and row["product_title"] for row in rows)


def test_pnl_marks_missing_cost_card_instead_of_estimating():
    ledger.seed_demo("demo")
    m8_report.seed_demo("demo")
    product = db.query_one("SELECT * FROM products WHERE workspace_id='demo' ORDER BY id LIMIT 1")
    db.execute("DELETE FROM m7_cost_cards WHERE workspace_id='demo' AND product_id=?", (product["id"],))
    pnl = ledger.pnl("demo", "month")
    assert any(gap["kind"] == "cost_card_missing" for gap in pnl["data_gaps"])
