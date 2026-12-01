"""B9 补充：调用记录摘要列（只存截断摘要 + 哈希，不存全文）

Revision ID: 0016_b9_call_summaries
Revises: 0015_b5a_reconcile_details
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0016_b9_call_summaries"
down_revision = "0015_b5a_reconcile_details"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plt_model_calls", sa.Column("request_summary", sa.Text(), nullable=True))
    op.add_column("plt_model_calls", sa.Column("response_summary", sa.Text(), nullable=True))
    op.create_check_constraint(
        "plt_model_calls_summary_short",
        "plt_model_calls",
        "(request_summary IS NULL OR char_length(request_summary) <= 200) AND "
        "(response_summary IS NULL OR char_length(response_summary) <= 200)",
    )


def downgrade() -> None:
    op.drop_constraint("plt_model_calls_summary_short", "plt_model_calls", type_="check")
    op.drop_column("plt_model_calls", "response_summary")
    op.drop_column("plt_model_calls", "request_summary")
