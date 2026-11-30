"""B3 内容生产：七张 cnt_ 表、约束与索引

Revision ID: 0005_b3_content
Revises: 0004_b2_listing
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_b3_content"
down_revision = "0004_b2_listing"
branch_labels = None
depends_on = None

UUID_PK = sa.text("gen_random_uuid()")

CHANNELS = ("ins", "tiktok")
COPYRIGHTS = ("unknown", "reference", "authorized", "own")
SET_STATUSES = ("select", "generate", "qa", "handoff", "blocked")
GEN_STATUSES = ("pending", "running", "succeeded", "failed")
STAGES = ("direction", "prompt", "qc", "generate", "return", "diagnose", "publish", "blocked")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    op.create_table(
        "cnt_samples",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("author", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("fingerprint", sa.Text(), nullable=True),
        sa.Column("duration_sec", sa.Numeric(10, 2), nullable=True),
        sa.Column(
            "metrics",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "metrics_missing",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("copyright", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("copyright_note", sa.Text(), nullable=True),
        sa.Column(
            "narrative",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(_in_list("channel", CHANNELS), name="cnt_samples_channel_values"),
        sa.CheckConstraint(_in_list("copyright", COPYRIGHTS), name="cnt_samples_copyright_values"),
        # R-03：已授权 / 自有必须写备注。
        sa.CheckConstraint(
            "copyright NOT IN ('authorized', 'own') OR "
            "(copyright_note IS NOT NULL AND btrim(copyright_note) <> '')",
            name="cnt_samples_copyright_note_required",
        ),
        # R-07：缺指纹必须带降级标记，不能混进「不重复」。
        sa.CheckConstraint(
            "(fingerprint IS NOT NULL AND btrim(fingerprint) <> '') "
            "OR narrative @> '{\"degraded\": true}'::jsonb",
            name="cnt_samples_degraded_mark",
        ),
    )
    op.create_index(
        "ux_cnt_samples_channel_external",
        "cnt_samples",
        ["channel", "external_id"],
        unique=True,
    )
    op.execute(
        "CREATE INDEX ix_cnt_samples_channel_collected ON cnt_samples (channel, collected_at DESC)"
    )
    op.create_index("ix_cnt_samples_fingerprint", "cnt_samples", ["fingerprint"])
    op.execute(
        "CREATE INDEX ix_cnt_samples_author_template ON cnt_samples (author, (narrative->>'template'))"
    )

    op.create_table(
        "cnt_batches",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column(
            "targets",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("per_target", sa.Integer(), nullable=False, server_default="50"),
        sa.Column(
            "counts",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text(
                "'{\"kept\": 0, \"duplicate\": 0, \"quota_dropped\": 0, \"degraded\": 0}'::jsonb"
            ),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(_in_list("channel", CHANNELS), name="cnt_batches_channel_values"),
        # R-01：先守卫类型，避免非数组 JSON 触发 SQL 异常而不是干净的约束拒绝。
        sa.CheckConstraint(
            "jsonb_typeof(targets) = 'array' AND jsonb_array_length(targets) <= 5",
            name="cnt_batches_targets_max_five",
        ),
        sa.CheckConstraint("per_target >= 1 AND per_target <= 200", name="cnt_batches_per_target_range"),
    )

    op.create_table(
        "cnt_sets",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="select"),
        sa.Column("style_thread_id", sa.Text(), nullable=True),
        sa.Column("qa_passed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(_in_list("status", SET_STATUSES), name="cnt_sets_status_values"),
        sa.CheckConstraint("qa_passed_count >= 0", name="cnt_sets_qa_count_nonnegative"),
        # R-14：交接时至少 2 张过 QA。
        sa.CheckConstraint(
            "status <> 'handoff' OR qa_passed_count >= 2",
            name="cnt_sets_handoff_needs_two",
        ),
    )

    op.create_table(
        "cnt_set_assets",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "set_id",
            sa.Uuid(),
            sa.ForeignKey("cnt_sets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # R-15：父图/素材必须是真实文件。
        sa.Column(
            "file_id",
            sa.Uuid(),
            sa.ForeignKey("core_files.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("role", sa.Text(), nullable=False, server_default="gallery"),
        sa.Column(
            "qa",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "parent_asset_id",
            sa.Uuid(),
            sa.ForeignKey("cnt_set_assets.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("region_ratio", sa.Numeric(5, 2), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "region_ratio IS NULL OR (region_ratio >= 0 AND region_ratio <= 45)",
            name="cnt_set_assets_region_limit",
        ),
    )
    op.create_index(
        "ux_cnt_set_assets_set_file",
        "cnt_set_assets",
        ["set_id", "file_id"],
        unique=True,
    )
    op.create_index("ix_cnt_set_assets_set", "cnt_set_assets", ["set_id"])

    op.create_table(
        "cnt_batches_gen",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("seed", sa.BigInteger(), nullable=True),
        sa.Column(
            "params",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(_in_list("status", GEN_STATUSES), name="cnt_batches_gen_status_values"),
    )
    # R-10：同一底图只能进一次生成任务；用表达式唯一索引，不新增列。
    op.execute(
        """
        CREATE UNIQUE INDEX ux_cnt_batches_gen_base
        ON cnt_batches_gen (product_id, (params->>'base_fingerprint'))
        WHERE jsonb_typeof(params) = 'object'
          AND params->>'base_fingerprint' IS NOT NULL
        """
    )

    op.create_table(
        "cnt_productions",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        # 只追加事件表在下方，级联删除会被触发器拦住；改用 RESTRICT。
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
        sa.Column(
            "set_id",
            sa.Uuid(),
            sa.ForeignKey("cnt_sets.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("stage", sa.Text(), nullable=False, server_default="direction"),
        sa.Column("rework_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("blocked_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(_in_list("stage", STAGES), name="cnt_productions_stage_values"),
        sa.CheckConstraint("rework_count >= 0 AND rework_count <= 2", name="cnt_productions_rework_limit"),
        # R-17：两次返工即阻断，阻断必须带原因。
        sa.CheckConstraint(
            "stage <> 'blocked' OR rework_count = 2",
            name="cnt_productions_blocked_after_two",
        ),
        sa.CheckConstraint(
            "rework_count < 2 OR stage = 'blocked'",
            name="cnt_productions_two_rework_blocks",
        ),
        sa.CheckConstraint(
            "stage <> 'blocked' OR (blocked_reason IS NOT NULL AND btrim(blocked_reason) <> '')",
            name="cnt_productions_blocked_needs_reason",
        ),
    )
    op.create_index(
        "ix_cnt_productions_store_stage",
        "cnt_productions",
        ["store_id", "stage"],
    )

    op.create_table(
        "cnt_production_events",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "production_id",
            sa.Uuid(),
            sa.ForeignKey("cnt_productions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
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
        "ix_cnt_production_events_production",
        "cnt_production_events",
        ["production_id", "created_at"],
    )
    op.execute(
        """
        CREATE TRIGGER cnt_production_events_append_only
        BEFORE UPDATE OR DELETE ON cnt_production_events
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation()
        """
    )
    # R-17：阻断是终态，不能改回其它段或清零返工次数。
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_blocked_reset() RETURNS trigger AS $$
        BEGIN
            IF OLD.stage = 'blocked' AND (
                NEW.stage <> 'blocked' OR NEW.rework_count <> OLD.rework_count
            ) THEN
                RAISE EXCEPTION 'blocked_terminal: 阻断后不能清零重试';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER cnt_productions_blocked_terminal
        BEFORE UPDATE ON cnt_productions
        FOR EACH ROW EXECUTE FUNCTION forbid_blocked_reset()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS cnt_productions_blocked_terminal ON cnt_productions")
    op.execute("DROP FUNCTION IF EXISTS forbid_blocked_reset()")
    op.execute("DROP TRIGGER IF EXISTS cnt_production_events_append_only ON cnt_production_events")
    op.drop_table("cnt_production_events")
    op.drop_table("cnt_productions")
    op.drop_table("cnt_batches_gen")
    op.drop_table("cnt_set_assets")
    op.drop_table("cnt_sets")
    op.drop_table("cnt_batches")
    op.drop_table("cnt_samples")
