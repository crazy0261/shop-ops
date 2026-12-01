"""B5A 补充：对账批次明细（四类差异可下钻）

`fin_reconcile_runs` 只有四类计数，票 03/06 要求「明细可下钻」与
AC-13 溯源。批次本身仍只读；这里只补一列 JSONB 存逐行判定。

Revision ID: 0015_b5a_reconcile_details
Revises: 0014_b4_plan_payload
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0015_b5a_reconcile_details"
down_revision = "0014_b4_plan_payload"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "fin_reconcile_runs",
        sa.Column(
            "details",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("fin_reconcile_runs", "details")
