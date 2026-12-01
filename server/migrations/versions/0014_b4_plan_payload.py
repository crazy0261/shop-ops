"""B4 补充：计划内容快照 payload（12 项预检与授权作废需要）

附录 A 只列了计划主键与排期字段，但 12 项预检要读文案 / 话题 / 素材 /
音乐 / 披露 / AI 标签 / 商品编号；这些必须随计划版本落库，否则授权作废
与预检都无法复算。只加一列 JSONB，不重建表。

Revision ID: 0014_b4_plan_payload
Revises: 0013_b3_set_copyright
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0014_b4_plan_payload"
down_revision = "0013_b3_set_copyright"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pub_plans",
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("pub_plans", "payload")
