"""B2B 队列：尝试次数上限调整为 3（D10 §5.1）

Revision ID: 0012_b2b_queue_attempts
Revises: 0011_b6c_events
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op

revision = "0012_b2b_queue_attempts"
down_revision = "0011_b6c_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("lst_queue_items_attempts_limit", "lst_queue_items", type_="check")
    op.create_check_constraint(
        "lst_queue_items_attempts_limit",
        "lst_queue_items",
        "attempts >= 0 AND attempts <= 3",
    )


def downgrade() -> None:
    op.drop_constraint("lst_queue_items_attempts_limit", "lst_queue_items", type_="check")
    op.create_check_constraint(
        "lst_queue_items_attempts_limit",
        "lst_queue_items",
        "attempts >= 0 AND attempts <= 2",
    )
