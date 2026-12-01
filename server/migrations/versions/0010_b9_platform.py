"""B9 平台与模型：四张 plt_ 表与 32 类能力白名单

Revision ID: 0010_b9_platform
Revises: 0009_b6_config
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010_b9_platform"
down_revision = "0009_b6_config"
branch_labels = None
depends_on = None

UUID_PK = sa.text("gen_random_uuid()")

CAPABILITIES = (
    "文本抽取", "文本文案", "文本翻译", "文本审核",
    "视觉描述", "视觉文字识别", "视觉对比",
    "图像生成", "图像编辑", "图像超分",
    "视频生成", "视频分析", "视频分镜",
    "语音合成", "语音识别",
    "文本分类", "文本复核",
    "视觉打标", "视觉质检",
    "发布文案", "资金解释", "选品评分",
    "Listing 标题", "Listing 卖点",
    "视频脚本", "图像提示词", "视频提示词",
    "内容质检", "经营诊断", "经营日报",
    "类目匹配", "合规检查",
)

CONNECTOR_KINDS = ("ali1688", "daren", "designkit", "model")
CONNECTOR_STATUSES = ("configured", "not_configured", "auth_failed")
HEALTH_DIMENSIONS = ("db", "queue", "external", "model", "disk")
SLOTS = ("api", "web", "worker", "scheduler", "schema", "model", "content")
CALL_STATUSES = ("success", "failed", "mock", "manual")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join("'" + value.replace("'", "''") + "'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    op.create_table(
        "plt_model_calls",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            sa.ForeignKey("cfg_stores.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("capability", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("vendor", sa.Text(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("switch_reason", sa.Text(), nullable=True),
        # R-06：只存摘要哈希，不存完整提示词/密钥。
        sa.Column("request_digest", sa.Text(), nullable=False),
        sa.Column("response_digest", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("cost_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        # R-05：能力只能取注册清单。
        sa.CheckConstraint(_in_list("capability", CAPABILITIES), name="plt_model_calls_capability_registered"),
        # R-02：切备用必须写原因。
        sa.CheckConstraint(
            "is_primary OR (switch_reason IS NOT NULL AND btrim(switch_reason) <> '')",
            name="plt_model_calls_switch_reason_required",
        ),
        sa.CheckConstraint(_in_list("status", CALL_STATUSES), name="plt_model_calls_status_values"),
        # R-03：MOCK 记录的 model 必须标 mock；只要 model=mock 就不得计费。
        sa.CheckConstraint(
            "status <> 'mock' OR model = 'mock'",
            name="plt_model_calls_mock_model",
        ),
        sa.CheckConstraint(
            "model <> 'mock' OR cost_cents = 0",
            name="plt_model_calls_mock_free",
        ),
        sa.CheckConstraint(
            "btrim(model) <> ''",
            name="plt_model_calls_model_nonempty",
        ),
        # R-06：摘要必须是 64 位十六进制哈希，禁止把完整提示词塞进摘要列。
        sa.CheckConstraint(
            "request_digest ~ '^[0-9a-f]{64}$'",
            name="plt_model_calls_request_digest_sha256",
        ),
        sa.CheckConstraint(
            "response_digest IS NULL OR response_digest ~ '^[0-9a-f]{64}$'",
            name="plt_model_calls_response_digest_sha256",
        ),
        sa.CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0",
            name="plt_model_calls_latency_nonnegative",
        ),
        sa.CheckConstraint("cost_cents >= 0", name="plt_model_calls_cost_nonnegative"),
    )
    op.create_index(
        "ix_plt_model_calls_store_created",
        "plt_model_calls",
        ["store_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_plt_model_calls_capability_status",
        "plt_model_calls",
        ["capability", "status", "created_at"],
    )

    op.create_table(
        "plt_connectors",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="not_configured"),
        sa.Column(
            "capabilities",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.CheckConstraint(_in_list("kind", CONNECTOR_KINDS), name="plt_connectors_kind_values"),
        sa.CheckConstraint(
            _in_list("status", CONNECTOR_STATUSES),
            name="plt_connectors_status_values",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(capabilities) = 'array'",
            name="plt_connectors_capabilities_array",
        ),
    )
    op.create_index("ux_plt_connectors_kind", "plt_connectors", ["kind"], unique=True)

    op.create_table(
        "plt_health_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("dimension", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            _in_list("dimension", HEALTH_DIMENSIONS),
            name="plt_health_snapshots_dimension_values",
        ),
    )
    op.create_index(
        "ix_plt_health_snapshots_captured",
        "plt_health_snapshots",
        ["dimension", sa.text("captured_at DESC")],
    )
    op.execute(
        """
        CREATE TRIGGER plt_health_snapshots_append_only
        BEFORE UPDATE OR DELETE ON plt_health_snapshots
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation()
        """
    )

    op.create_table(
        "plt_versions",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("slot", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        # R-08：七个版本位可配。
        sa.CheckConstraint(_in_list("slot", SLOTS), name="plt_versions_slot_values"),
        sa.CheckConstraint("btrim(version) <> ''", name="plt_versions_version_nonempty"),
    )
    op.create_index("ux_plt_versions_slot", "plt_versions", ["slot"], unique=True)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS plt_health_snapshots_append_only ON plt_health_snapshots")
    op.drop_table("plt_versions")
    op.drop_table("plt_health_snapshots")
    op.drop_table("plt_connectors")
    op.drop_table("plt_model_calls")
