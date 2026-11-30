"""B2 选品定价：prc_cost_cards / prc_market_inputs / prc_runs / prc_decisions

Revision ID: 0003_b2_pricing
Revises: 0002_b1_sourcing
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_b2_pricing"
down_revision = "0002_b1_sourcing"
branch_labels = None
depends_on = None

WORKSPACE_DEFAULT = sa.text("'00000000-0000-0000-0000-000000000001'::uuid")
UUID_PK = sa.text("gen_random_uuid()")

VERDICTS = ("worth", "watch", "pass")
# R-03：判定只允许三个英文词；不出分的行 verdict 为空。
VERDICT_CHECK = "verdict IS NULL OR verdict IN (" + ", ".join(f"'{value}'" for value in VERDICTS) + ")"


def upgrade() -> None:
    op.create_table(
        "prc_cost_cards",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("purchase", sa.Numeric(12, 2), nullable=True),
        sa.Column("first_leg", sa.Numeric(12, 2), nullable=True),
        sa.Column("last_leg", sa.Numeric(12, 2), nullable=True),
        sa.Column("commission", sa.Numeric(12, 2), nullable=True),
        sa.Column("ads", sa.Numeric(12, 2), nullable=True),
        sa.Column("return_loss", sa.Numeric(12, 2), nullable=True),
        sa.Column("billable_weight", sa.Numeric(12, 3), nullable=True),
        # 落地成本是派生列：只能由库计算，应用层不许手写。
        sa.Column(
            "landed_cost",
            sa.Numeric(12, 2),
            sa.Computed("purchase + first_leg + last_leg"),
        ),
        sa.Column("breakeven", sa.Numeric(12, 2), nullable=True),
        sa.Column("weight_basis", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        *[
            sa.CheckConstraint(f"{column} IS NULL OR {column} >= 0", name=f"prc_cost_cards_{column}_nonnegative")
            for column in ("purchase", "first_leg", "last_leg", "commission", "ads", "return_loss", "billable_weight")
        ],
    )
    # 默认卡唯一：store_id 为空时也只能有一行（PG15+ NULLS NOT DISTINCT）。
    op.execute(
        """
        CREATE UNIQUE INDEX ux_prc_cost_cards_product_store
        ON prc_cost_cards (product_id, store_id) NULLS NOT DISTINCT
        """
    )
    # 店铺删除时要级联找卡，store_id 需要独立索引。
    op.create_index("ix_prc_cost_cards_store", "prc_cost_cards", ["store_id"])

    op.create_table(
        "prc_market_inputs",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("market_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("category_fee_rate", sa.Numeric(6, 4), nullable=True),
        sa.Column("same_sku_supply", sa.Integer(), nullable=True),
        sa.Column("price_band", sa.Text(), nullable=True),
        sa.Column("review_barrier", sa.Text(), nullable=True),
        sa.Column("visual_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("scene_count", sa.Integer(), nullable=True),
        sa.Column(
            "pain_keywords",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "source",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "market_price IS NULL OR market_price >= 0",
            name="prc_market_inputs_market_price_nonnegative",
        ),
        # 费率 ≥100% 会让保本价除零；库层直接拒绝。
        sa.CheckConstraint(
            "category_fee_rate IS NULL OR (category_fee_rate >= 0 AND category_fee_rate < 1)",
            name="prc_market_inputs_fee_rate_range",
        ),
        sa.CheckConstraint(
            "same_sku_supply IS NULL OR same_sku_supply >= 0",
            name="prc_market_inputs_supply_nonnegative",
        ),
        sa.CheckConstraint(
            "scene_count IS NULL OR scene_count >= 0",
            name="prc_market_inputs_scene_nonnegative",
        ),
        sa.CheckConstraint(
            "visual_score IS NULL OR visual_score BETWEEN 0 AND 100",
            name="prc_market_inputs_visual_range",
        ),
    )
    op.create_index(
        "ux_prc_market_inputs_product",
        "prc_market_inputs",
        ["product_id"],
        unique=True,
    )

    op.create_table(
        "prc_runs",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("workspace_id", sa.Uuid(), nullable=False, server_default=WORKSPACE_DEFAULT),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("weights", postgresql.JSONB(), nullable=False),
        sa.Column("product_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("missing_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("has_demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ux_prc_runs_identity",
        "prc_runs",
        ["workspace_id", "fingerprint"],
        unique=True,
    )

    op.create_table(
        "prc_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("prc_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("margin_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("compete_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("content_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("total_score", sa.Numeric(5, 2), nullable=True),
        # 不出分的行没有结论词；有结论时只能是 worth / watch / pass。
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("hard_gate_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("capped_reason", sa.Text(), nullable=True),
        sa.Column(
            "detail",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.CheckConstraint(VERDICT_CHECK, name="prc_decisions_verdict_check"),
        # 有分数必须有结论；硬门槛的 pass 可以没有分数（直接不做）。
        sa.CheckConstraint(
            "total_score IS NULL OR verdict IS NOT NULL",
            name="prc_decisions_score_needs_verdict",
        ),
        sa.CheckConstraint(
            "margin_score IS NULL OR margin_score BETWEEN 0 AND 45",
            name="prc_decisions_margin_range",
        ),
        sa.CheckConstraint(
            "compete_score IS NULL OR compete_score BETWEEN 0 AND 30",
            name="prc_decisions_compete_range",
        ),
        sa.CheckConstraint(
            "content_score IS NULL OR content_score BETWEEN 0 AND 25",
            name="prc_decisions_content_range",
        ),
        sa.CheckConstraint(
            "total_score IS NULL OR total_score BETWEEN 0 AND 100",
            name="prc_decisions_total_range",
        ),
    )
    op.create_index(
        "ux_prc_decisions_run_product",
        "prc_decisions",
        ["run_id", "product_id"],
        unique=True,
    )
    # 不出分的行 total_score 为空；排序必须 NULLS LAST，避免「未评分」排第一。
    op.execute(
        """
        CREATE INDEX ix_prc_decisions_run_total
        ON prc_decisions (run_id, total_score DESC NULLS LAST)
        """
    )
    op.create_index(
        "ix_prc_decisions_run_verdict",
        "prc_decisions",
        ["run_id", "verdict"],
    )
    # run_id 是随机 UUID，不能表达时间先后；查「最近一次结论」要 join prc_runs.created_at。
    op.create_index(
        "ix_prc_decisions_product_run",
        "prc_decisions",
        ["product_id", "run_id"],
    )

    # 批次只读：权重快照与指纹不可更新，旧批次不可删；结论同样不可改。
    for table in ("prc_runs", "prc_decisions"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_read_only
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION forbid_mutation()
            """
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS prc_decisions_read_only ON prc_decisions")
    op.execute("DROP TRIGGER IF EXISTS prc_runs_read_only ON prc_runs")
    op.drop_table("prc_decisions")
    op.drop_table("prc_runs")
    op.drop_table("prc_market_inputs")
    op.drop_table("prc_cost_cards")
