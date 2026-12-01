"""B6C 事件：去掉 store 外键，避免删空店时触发只追加拦截

Revision ID: 0011_b6c_events
Revises: 0010_b9_platform
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op

revision = "0011_b6c_events"
down_revision = "0010_b9_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # core_events 只追加；FK 的 SET NULL 会在删店时 UPDATE 事件行而被触发器拦住。
    # 事件保留历史 store_id，不再以外键约束删店。
    op.drop_constraint("core_events_store_id_fkey", "core_events", type_="foreignkey")


def downgrade() -> None:
    op.create_foreign_key(
        "core_events_store_id_fkey",
        "core_events",
        "cfg_stores",
        ["store_id"],
        ["id"],
        ondelete="SET NULL",
    )
