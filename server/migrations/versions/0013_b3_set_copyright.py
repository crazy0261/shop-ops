"""B3 补充：图组版权确认字段（R-14 建组门槛）

`cnt_sets` 在附录 A 里漏了版权字段，但 R-14 要求「≥2 张过 QA + 确认版权」
才能建组，交接时还要按版权置灰。这里补两列，不重建表、不动已有数据。

Revision ID: 0013_b3_set_copyright
Revises: 0012_b2b_queue_attempts
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0013_b3_set_copyright"
down_revision = "0012_b2b_queue_attempts"
branch_labels = None
depends_on = None

COPYRIGHTS = ("unknown", "reference", "authorized", "own")


def upgrade() -> None:
    op.add_column(
        "cnt_sets",
        sa.Column("copyright", sa.Text(), nullable=False, server_default="unknown"),
    )
    op.add_column("cnt_sets", sa.Column("copyright_note", sa.Text(), nullable=True))
    values = ", ".join(f"'{value}'" for value in COPYRIGHTS)
    op.create_check_constraint(
        "cnt_sets_copyright_values", "cnt_sets", f"copyright IN ({values})"
    )
    op.create_check_constraint(
        "cnt_sets_copyright_note_required",
        "cnt_sets",
        "copyright NOT IN ('authorized', 'own') OR "
        "(copyright_note IS NOT NULL AND btrim(copyright_note) <> '')",
    )


def downgrade() -> None:
    op.drop_constraint("cnt_sets_copyright_note_required", "cnt_sets", type_="check")
    op.drop_constraint("cnt_sets_copyright_values", "cnt_sets", type_="check")
    op.drop_column("cnt_sets", "copyright_note")
    op.drop_column("cnt_sets", "copyright")
