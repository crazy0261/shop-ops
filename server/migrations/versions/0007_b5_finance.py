"""B5 资金：六张 fin_ 表、定点金额与对账只读

Revision ID: 0007_b5_finance
Revises: 0006_b4_publish
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_b5_finance"
down_revision = "0006_b4_publish"
branch_labels = None
depends_on = None

UUID_PK = sa.text("gen_random_uuid()")
DIFF_KEYS = ("fee_diff", "no_entry", "amount_mismatch", "date_diff")
DIFF_OBJECT = "{" + ", ".join(f'"{key}": 0' for key in DIFF_KEYS) + "}"
DIFF_CHECK = (
    "jsonb_typeof(diff_counts) = 'object' AND "
    "diff_counts ?& ARRAY[" + ", ".join(f"'{key}'" for key in DIFF_KEYS) + "] AND "
    + " AND ".join(f"diff_counts->>'{key}' ~ '^[0-9]+$'" for key in DIFF_KEYS)
)


def upgrade() -> None:
    op.create_table(
        "fin_cost_cards",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("purchase", sa.Numeric(12, 2), nullable=True),
        sa.Column("first_leg", sa.Numeric(12, 2), nullable=True),
        sa.Column("packing", sa.Numeric(12, 2), nullable=True),
        # R-06：落地成本 = 采购 + 头程 + 包装，派生值不可手写。
        sa.Column(
            "landed_cost",
            sa.Numeric(12, 2),
            sa.Computed("purchase + first_leg + packing"),
        ),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "purchase IS NULL OR purchase >= 0",
            name="fin_cost_cards_purchase_nonnegative",
        ),
        sa.CheckConstraint(
            "first_leg IS NULL OR first_leg >= 0",
            name="fin_cost_cards_first_leg_nonnegative",
        ),
        sa.CheckConstraint(
            "packing IS NULL OR packing >= 0",
            name="fin_cost_cards_packing_nonnegative",
        ),
    )
    op.create_index(
        "ux_fin_cost_cards_store_product_date",
        "fin_cost_cards",
        ["store_id", "product_id", "effective_date"],
        unique=True,
    )
    op.execute(
        "CREATE INDEX ix_fin_cost_cards_select "
        "ON fin_cost_cards (store_id, product_id, effective_date DESC)"
    )

    op.create_table(
        "fin_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("masked_no", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')",
            name="fin_accounts_status_values",
        ),
    )

    op.create_table(
        "fin_settlements",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("platform_no", sa.Text(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("gross", sa.Numeric(12, 2), nullable=True),
        sa.Column("fee", sa.Numeric(12, 2), nullable=True),
        sa.Column("refund", sa.Numeric(12, 2), nullable=True),
        sa.Column("net", sa.Numeric(12, 2), nullable=True),
        sa.Column(
            "raw",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.CheckConstraint(
            "period_start <= period_end",
            name="fin_settlements_period_ordered",
        ),
    )
    op.create_index(
        "ux_fin_settlements_store_no_period",
        "fin_settlements",
        ["store_id", "platform_no", "period_start"],
        unique=True,
    )
    # 供分录复合外键校验「分录店铺 = 结算单店铺」。
    op.create_index(
        "ux_fin_settlements_store_id",
        "fin_settlements",
        ["store_id", "id"],
        unique=True,
    )
    op.create_index(
        "ix_fin_settlements_store_period",
        "fin_settlements",
        ["store_id", "period_start"],
    )

    op.create_table(
        "fin_entries",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("settlement_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["store_id", "settlement_id"],
            ["fin_settlements.store_id", "fin_settlements.id"],
            ondelete="RESTRICT",
            name="fin_entries_store_settlement_fkey",
        ),
        sa.Column("entry_type", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        # 发生日汇率固化在分录上；缺失即为 null，不回退。
        sa.Column("fx_rate_used", sa.Numeric(18, 8), nullable=True),
        sa.CheckConstraint(
            "fx_rate_used IS NULL OR fx_rate_used > 0",
            name="fin_entries_fx_rate_positive",
        ),
        sa.Column("source", sa.Text(), nullable=False),
    )
    op.create_index(
        "ux_fin_entries_store_source",
        "fin_entries",
        ["store_id", "source"],
        unique=True,
    )
    op.create_index("ix_fin_entries_store_date", "fin_entries", ["store_id", "occurred_on"])
    op.create_index(
        "ix_fin_entries_store_type_settlement",
        "fin_entries",
        ["store_id", "entry_type", "settlement_id"],
    )

    op.create_table(
        "fin_reconcile_runs",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False),
        sa.Column("matched_count", sa.Integer(), nullable=False),
        sa.Column(
            "diff_counts",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text(f"'{DIFF_OBJECT}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("total_count >= 0", name="fin_reconcile_runs_total_nonnegative"),
        sa.CheckConstraint(
            "matched_count >= 0 AND matched_count <= total_count",
            name="fin_reconcile_runs_matched_range",
        ),
        # R-09：四类差异必须齐全，不能合并成「其他」。
        sa.CheckConstraint(DIFF_CHECK, name="fin_reconcile_runs_four_diffs"),
    )
    op.create_index(
        "ix_fin_reconcile_runs_store_created",
        "fin_reconcile_runs",
        ["store_id", "created_at"],
    )
    op.execute(
        """
        CREATE TRIGGER fin_reconcile_runs_read_only
        BEFORE UPDATE OR DELETE ON fin_reconcile_runs
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation()
        """
    )

    op.create_table(
        "fin_fx_rates",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("base_currency", sa.Text(), nullable=False),
        sa.Column("quote_currency", sa.Text(), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(18, 8), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.CheckConstraint("rate > 0", name="fin_fx_rates_rate_positive"),
    )
    op.create_index(
        "ux_fin_fx_rates_pair_date",
        "fin_fx_rates",
        ["base_currency", "quote_currency", "rate_date"],
        unique=True,
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS fin_reconcile_runs_read_only ON fin_reconcile_runs")
    op.drop_table("fin_fx_rates")
    op.drop_table("fin_reconcile_runs")
    op.drop_table("fin_entries")
    op.drop_table("fin_settlements")
    op.drop_table("fin_accounts")
    op.drop_table("fin_cost_cards")
