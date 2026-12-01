"""B5B 经营洞察：五张 ins_ 表、指标与日报唯一

Revision ID: 0008_b5_insight
Revises: 0007_b5_finance
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008_b5_insight"
down_revision = "0007_b5_finance"
branch_labels = None
depends_on = None

UUID_PK = sa.text("gen_random_uuid()")

RULE_CODES = (
    "gmv_drop", "refund_high", "spend_no_orders", "views_drop",
    "metric_missing", "gmv_spike", "no_data",
)
LEVELS = ("high", "medium", "low")
REPORT_STATUSES = ("generated", "recalculated", "no_data")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    op.create_table(
        "ins_metric_imports",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("mapping_version", sa.Text(), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "missing_columns",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("rows >= 0", name="ins_metric_imports_rows_nonnegative"),
        sa.CheckConstraint(
            "jsonb_typeof(missing_columns) = 'array'",
            name="ins_metric_imports_missing_array",
        ),
    )

    op.create_table(
        "ins_metrics",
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
        sa.Column("stat_date", sa.Date(), nullable=False),
        sa.Column("gmv", sa.Numeric(12, 2), nullable=True),
        sa.Column("orders", sa.Integer(), nullable=True),
        sa.Column("ad_gmv", sa.Numeric(12, 2), nullable=True),
        sa.Column("ad_spend", sa.Numeric(12, 2), nullable=True),
        sa.Column("visitors", sa.Integer(), nullable=True),
        sa.Column("source_row", sa.Text(), nullable=True),
        # R-02：空 = 缺失，与 0 严格区分；有值时不许为负。
        *[
            sa.CheckConstraint(
                f"{column} IS NULL OR {column} >= 0",
                name=f"ins_metrics_{column}_nonnegative",
            )
            for column in ("gmv", "orders", "ad_gmv", "ad_spend", "visitors")
        ],
    )
    op.create_index(
        "ux_ins_metrics_store_product_date",
        "ins_metrics",
        ["store_id", "product_id", "stat_date"],
        unique=True,
    )
    op.create_index(
        "ix_ins_metrics_store_date_product",
        "ins_metrics",
        ["store_id", "stat_date", "product_id"],
    )
    op.execute(
        "CREATE INDEX ix_ins_metrics_store_product_date_desc "
        "ON ins_metrics (store_id, product_id, stat_date DESC)"
    )

    op.create_table(
        "ins_reports",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column(
            "baseline_meta",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            _in_list("status", REPORT_STATUSES),
            name="ins_reports_status_values",
        ),
        # no_data 之外必须有基线元信息，否则环比不可复算。
        sa.CheckConstraint(
            "status = 'no_data' OR baseline_meta <> '{}'::jsonb",
            name="ins_reports_baseline_meta_required",
        ),
    )
    op.create_index(
        "ux_ins_reports_store_date",
        "ins_reports",
        ["store_id", "report_date"],
        unique=True,
    )
    op.execute(
        "CREATE INDEX ix_ins_reports_store_date_desc "
        "ON ins_reports (store_id, report_date DESC)"
    )

    op.create_table(
        "ins_diagnostics",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "report_id",
            sa.Uuid(),
            sa.ForeignKey("ins_reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_code", sa.Text(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("metric", sa.Text(), nullable=True),
        sa.Column("current_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("baseline_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("delta", sa.Numeric(12, 4), nullable=True),
        sa.Column("source_row", sa.Text(), nullable=True),
        sa.Column("advice", sa.Text(), nullable=True),
        sa.CheckConstraint(
            _in_list("rule_code", RULE_CODES),
            name="ins_diagnostics_rule_codes",
        ),
        sa.CheckConstraint(
            _in_list("level", LEVELS),
            name="ins_diagnostics_levels",
        ),
    )
    op.create_index("ix_ins_diagnostics_report", "ins_diagnostics", ["report_id"])

    op.create_table(
        "ins_gaps",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
    )
    op.create_index(
        "ux_ins_gaps_store_date_kind",
        "ins_gaps",
        ["store_id", "report_date", "kind"],
        unique=True,
    )
    op.create_index("ix_ins_gaps_store_date", "ins_gaps", ["store_id", "report_date"])


def downgrade() -> None:
    op.drop_table("ins_gaps")
    op.drop_table("ins_diagnostics")
    op.drop_table("ins_reports")
    op.drop_table("ins_metrics")
    op.drop_table("ins_metric_imports")
