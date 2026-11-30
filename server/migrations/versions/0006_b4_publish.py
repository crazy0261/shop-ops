"""B4 发布：六张 pub_ 表、本地/远端双状态与约束

Revision ID: 0006_b4_publish
Revises: 0005_b3_content
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0006_b4_publish"
down_revision = "0005_b3_content"
branch_labels = None
depends_on = None

UUID_PK = sa.text("gen_random_uuid()")

# D5 §4（附录 A 末尾状态名与 §4 不一致，以 §4 为准）。
LOCAL_STATUSES = (
    "draft", "prechecked", "ready", "authorized", "publishing",
    "published", "to_verify", "missed", "failed", "archived",
)
REMOTE_STATUSES = ("not_submitted", "processing", "success", "failed", "to_verify")
CONTENT_TYPES = ("video", "image")
SOURCE_KINDS = ("production", "set", "manual")
CHANNELS = ("real", "sandbox", "browser")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    op.create_table(
        "pub_plans",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        # D5 R-01/R-02：店铺与账号必填；店铺删除不级联业务数据。
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("plan_no", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("local_status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        # D5 R-12：三轨，计划创建时定轨，不允许自动改。
        sa.Column("channel", sa.Text(), nullable=False, server_default="sandbox"),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.Text(), nullable=True),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("language", sa.Text(), nullable=True),
        sa.CheckConstraint(_in_list("content_type", CONTENT_TYPES), name="pub_plans_content_type_values"),
        sa.CheckConstraint(_in_list("source_kind", SOURCE_KINDS), name="pub_plans_source_kind_values"),
        sa.CheckConstraint(_in_list("local_status", LOCAL_STATUSES), name="pub_plans_local_status_values"),
        sa.CheckConstraint(_in_list("channel", CHANNELS), name="pub_plans_channel_values"),
        sa.CheckConstraint("version > 0", name="pub_plans_version_positive"),
        # R-08：已授权/发布中必须有排期。
        sa.CheckConstraint(
            "local_status NOT IN ('authorized', 'publishing') OR scheduled_at IS NOT NULL",
            name="pub_plans_authorized_needs_schedule",
        ),
    )
    op.create_index("ux_pub_plans_plan_no", "pub_plans", ["plan_no"], unique=True)
    op.create_index(
        "ix_pub_plans_store_status_schedule",
        "pub_plans",
        ["store_id", "local_status", "scheduled_at"],
    )
    op.create_index("ix_pub_plans_store_schedule", "pub_plans", ["store_id", "scheduled_at"])
    op.execute(
        "CREATE INDEX ix_pub_plans_store_account_schedule "
        "ON pub_plans (store_id, account_id, scheduled_at DESC)"
    )

    op.create_table(
        "pub_authorizations",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "plan_id",
            sa.Uuid(),
            sa.ForeignKey("pub_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("authorized_by", sa.Text(), nullable=False),
        sa.Column(
            "authorized_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("acknowledged", sa.Boolean(), nullable=False),
        sa.CheckConstraint("acknowledged", name="pub_authorizations_acknowledged"),
        sa.CheckConstraint("version > 0", name="pub_authorizations_version_positive"),
    )
    op.create_index(
        "ux_pub_authorizations_plan_version",
        "pub_authorizations",
        ["plan_id", "version"],
        unique=True,
    )

    op.create_table(
        "pub_receipts",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "plan_id",
            sa.Uuid(),
            sa.ForeignKey("pub_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("platform_post_id", sa.Text(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "btrim(platform_post_id) <> ''",
            name="pub_receipts_post_id_nonempty",
        ),
    )
    op.create_index("ux_pub_receipts_plan", "pub_receipts", ["plan_id"], unique=True)

    op.create_table(
        "pub_remote_status",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "plan_id",
            sa.Uuid(),
            sa.ForeignKey("pub_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("remote_status", sa.Text(), nullable=False),
        sa.Column(
            "raw",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            _in_list("remote_status", REMOTE_STATUSES),
            name="pub_remote_status_values",
        ),
    )
    op.create_index("ux_pub_remote_status_plan", "pub_remote_status", ["plan_id"], unique=True)

    op.create_table(
        "pub_handoffs",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "plan_id",
            sa.Uuid(),
            sa.ForeignKey("pub_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("filled_post_url", sa.Text(), nullable=True),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=True),
        # R-16：回填必须写帖子地址。
        sa.CheckConstraint(
            "filled_at IS NULL OR "
            "(filled_post_url IS NOT NULL AND btrim(filled_post_url) <> '')",
            name="pub_handoffs_fill_needs_url",
        ),
    )
    op.create_index("ux_pub_handoffs_plan", "pub_handoffs", ["plan_id"], unique=True)

    op.create_table(
        "pub_events",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "plan_id",
            sa.Uuid(),
            sa.ForeignKey("pub_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("from_status", sa.Text(), nullable=True),
        sa.Column("to_status", sa.Text(), nullable=True),
        sa.Column(
            "detail",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_pub_events_plan_created",
        "pub_events",
        ["plan_id", "created_at"],
    )
    op.execute(
        """
        CREATE TRIGGER pub_events_append_only
        BEFORE UPDATE OR DELETE ON pub_events
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS pub_events_append_only ON pub_events")
    op.drop_table("pub_events")
    op.drop_table("pub_handoffs")
    op.drop_table("pub_remote_status")
    op.drop_table("pub_receipts")
    op.drop_table("pub_authorizations")
    op.drop_table("pub_plans")
