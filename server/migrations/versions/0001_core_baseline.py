"""B0 基线：cfg_stores 与六张 core_ 表

Revision ID: 0001_core_baseline
Revises:
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_core_baseline"
down_revision = None
branch_labels = None
depends_on = None

TASK_STATUSES = ("pending", "running", "done", "failed", "interrupted", "cancelled", "dead")
DELIVERY_STATUSES = ("pending", "delivered", "failed")
GAP_KINDS = ("metric", "field", "capability")
STORE_STATUSES = ("enabled", "disabled")

UUID_PK = sa.text("gen_random_uuid()")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    # 建表顺序：cfg_stores → 外键引用它的四张 core_ → 无外键的两张 core_。
    op.create_table(
        "cfg_stores",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("country", sa.Text(), nullable=False),
        sa.Column("authorization_url", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="enabled"),
        sa.Column("is_test", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("char_length(alias) BETWEEN 1 AND 12", name="cfg_stores_alias_len"),
        sa.CheckConstraint("btrim(country) <> ''", name="cfg_stores_country_nonempty"),
        sa.CheckConstraint(_in_list("status", STORE_STATUSES), name="cfg_stores_status_values"),
    )
    op.create_index(
        "ux_cfg_stores_alias_lower",
        "cfg_stores",
        [sa.text("lower(alias)")],
        unique=True,
    )
    op.create_index(
        "ix_cfg_stores_status_created",
        "cfg_stores",
        ["status", "created_at"],
    )

    op.create_table(
        "core_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("token_digest", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    op.create_table(
        "core_events",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("aggregate_type", sa.Text(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("delivery_status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(_in_list("delivery_status", DELIVERY_STATUSES), name="core_events_delivery_values"),
    )
    op.create_index(
        "ix_core_events_aggregate",
        "core_events",
        ["aggregate_type", "aggregate_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_core_events_pending",
        "core_events",
        ["delivery_status"],
        postgresql_where=sa.text("delivery_status IN ('pending', 'failed')"),
    )

    op.create_table(
        "core_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("reclaim_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("error_kind", sa.Text(), nullable=True),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(_in_list("status", TASK_STATUSES), name="core_tasks_status_values"),
        sa.CheckConstraint("attempts >= 0", name="core_tasks_attempts_nonnegative"),
        sa.CheckConstraint("max_attempts >= 1", name="core_tasks_max_attempts_positive"),
        sa.CheckConstraint("reclaim_count BETWEEN 0 AND 3", name="core_tasks_reclaim_limit"),
        sa.CheckConstraint(
            "(kind <> 'publish' AND kind NOT LIKE 'publish.%') OR max_attempts = 1",
            name="core_tasks_publish_no_auto_retry",
        ),
    )
    op.create_index(
        "ix_core_tasks_pending",
        "core_tasks",
        ["status", "created_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_core_tasks_lease",
        "core_tasks",
        ["lease_until"],
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index("ix_core_tasks_kind_status", "core_tasks", ["kind", "status"])

    op.create_table(
        "core_files",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("fingerprint", sa.Text(), nullable=False, unique=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mime", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("owner_domain", sa.Text(), nullable=False),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("size_bytes >= 0", name="core_files_size_nonnegative"),
    )

    op.create_table(
        "core_gaps",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("ref_id", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        sa.Column("for_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(_in_list("kind", GAP_KINDS), name="core_gaps_kind_values"),
    )
    op.create_index(
        "ux_core_gaps_identity",
        "core_gaps",
        ["kind", "scope", "ref_id", sa.text("COALESCE(for_date, DATE '0001-01-01')")],
        unique=True,
    )
    op.create_index("ix_core_gaps_kind_status", "core_gaps", ["kind", "status"])

    op.create_table(
        "core_audits",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("actor_kind", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("object_type", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Uuid(), nullable=True),
        sa.Column("field_digest", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # 只追加表：事件与审计拒绝 UPDATE / DELETE。
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'append_only_violation: %.% 只允许追加',
                TG_TABLE_SCHEMA, TG_TABLE_NAME;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in ("core_events", "core_audits"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_append_only
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
            """
        )

    # 测试店标记只可从假到真，不可被清空（D08 R-02）。
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_clearing_test_flag() RETURNS trigger AS $$
        BEGIN
            IF OLD.is_test AND NOT NEW.is_test THEN
                RAISE EXCEPTION 'test_flag_immutable: is_test 不可由真改假';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER cfg_stores_test_flag_guard
        BEFORE UPDATE ON cfg_stores
        FOR EACH ROW EXECUTE FUNCTION forbid_clearing_test_flag();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS cfg_stores_test_flag_guard ON cfg_stores")
    for table in ("core_events", "core_audits"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}")
    op.execute("DROP FUNCTION IF EXISTS forbid_clearing_test_flag()")
    op.execute("DROP FUNCTION IF EXISTS forbid_mutation()")

    op.drop_table("core_audits")
    op.drop_table("core_gaps")
    op.drop_table("core_files")
    op.drop_table("core_tasks")
    op.drop_table("core_events")
    op.drop_table("core_sessions")
    op.drop_table("cfg_stores")
