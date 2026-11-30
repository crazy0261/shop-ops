"""B6 店铺与配置：新增 cfg_accounts / cfg_plugins / cfg_credentials

Revision ID: 0009_b6_config
Revises: 0008_b5_insight
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009_b6_config"
down_revision = "0008_b5_insight"
branch_labels = None
depends_on = None

UUID_PK = sa.text("gen_random_uuid()")

AUTH_STATUSES = ("authorized", "expired", "not_authorized")
PLUGIN_KINDS = ("ali1688", "daren", "designkit")
HOLDER_TYPES = ("store", "creator", "plugin")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    # cfg_stores 已存在且字段/约束与附录 A 一致，只保留旧数据，不重建。

    op.create_table(
        "cfg_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "store_id",
            sa.Uuid(),
            # 空店可删：账号随店铺删除；有业务数据的店在接口层被 409 拦住。
            sa.ForeignKey("cfg_stores.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform_handle", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("auth_status", sa.Text(), nullable=False, server_default="not_authorized"),
        sa.Column("quota_text", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        # R-11：平台号必须 @ 开头。
        sa.CheckConstraint(
            "platform_handle LIKE '@%' AND length(platform_handle) > 1",
            name="cfg_accounts_handle_at_prefix",
        ),
        sa.CheckConstraint(
            _in_list("auth_status", AUTH_STATUSES),
            name="cfg_accounts_auth_status_values",
        ),
    )
    # R-11：同店同平台号唯一，忽略大小写。
    op.execute(
        "CREATE UNIQUE INDEX ux_cfg_accounts_store_handle "
        "ON cfg_accounts (store_id, lower(platform_handle))"
    )
    op.create_index(
        "ix_cfg_accounts_store_auth",
        "cfg_accounts",
        ["store_id", "auth_status"],
    )

    op.create_table(
        "cfg_plugins",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "config",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("last_test_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_result", sa.Text(), nullable=True),
        sa.CheckConstraint(_in_list("kind", PLUGIN_KINDS), name="cfg_plugins_kind_values"),
    )
    op.create_index("ux_cfg_plugins_kind", "cfg_plugins", ["kind"], unique=True)
    # R-13：插件只可增改，不可删除。
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_plugin_delete() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'plugin_immutable: 插件只可新增与修改，不可删除';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER cfg_plugins_no_delete
        BEFORE DELETE ON cfg_plugins
        FOR EACH ROW EXECUTE FUNCTION forbid_plugin_delete()
        """
    )

    op.create_table(
        "cfg_credentials",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("holder_type", sa.Text(), nullable=False),
        sa.Column("holder_id", sa.Uuid(), nullable=False),
        sa.Column("field_key", sa.Text(), nullable=False),
        # R-13/R-14：只存密文与后端生成的掩码，无明文列。
        sa.Column("cipher_text", sa.Text(), nullable=False),
        sa.Column("masked", sa.Text(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            _in_list("holder_type", HOLDER_TYPES),
            name="cfg_credentials_holder_type_values",
        ),
        sa.CheckConstraint(
            "btrim(cipher_text) <> ''",
            name="cfg_credentials_cipher_nonempty",
        ),
        sa.CheckConstraint("btrim(masked) <> ''", name="cfg_credentials_masked_nonempty"),
        sa.CheckConstraint("key_version > 0", name="cfg_credentials_key_version_positive"),
    )
    # 一个持有者可以有多个字段（app_key / app_secret / auth_url）。
    op.create_index(
        "ux_cfg_credentials_holder_field",
        "cfg_credentials",
        ["holder_type", "holder_id", "field_key"],
        unique=True,
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS cfg_plugins_no_delete ON cfg_plugins")
    op.execute("DROP FUNCTION IF EXISTS forbid_plugin_delete()")
    op.drop_table("cfg_credentials")
    op.drop_table("cfg_plugins")
    op.drop_table("cfg_accounts")
