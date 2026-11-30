"""B2B 上架与 Listing：五张 lst_ 表、约束与索引

Revision ID: 0004_b2_listing
Revises: 0003_b2_pricing
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_b2_listing"
down_revision = "0003_b2_pricing"
branch_labels = None
depends_on = None

UUID_PK = sa.text("gen_random_uuid()")

# D3 §4.1 / §4.2（附录 A 末尾的状态摘要与 §4 不一致，以 §4 为准）。
LISTING_STATUSES = ("draft", "prechecked", "ready", "submitted", "online", "rejected", "paused")
QUEUE_STATUSES = ("needs_work", "queued", "uploading", "listed", "failed", "paused")
INTERVALS = (10, 20, 30, 60)


def _in_list(column: str, values: tuple) -> str:
    if values and isinstance(values[0], int):
        joined = ", ".join(str(value) for value in values)
    else:
        joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def upgrade() -> None:
    op.create_table(
        "lst_listings",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        # D8 R-07：有 Listing 的店铺只能停用，不能删；不级联。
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
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("category_leaf", sa.Text(), nullable=True),
        # AGENTS.md 第 6 条：非 ② 域金额用整数分。
        sa.Column("price", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column(
            "source_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.CheckConstraint(_in_list("status", LISTING_STATUSES), name="lst_listings_status_values"),
        sa.CheckConstraint("version > 0", name="lst_listings_version_positive"),
        sa.CheckConstraint("price IS NULL OR price >= 0", name="lst_listings_price_nonnegative"),
    )
    op.create_index(
        "ux_lst_listings_store_product",
        "lst_listings",
        ["store_id", "product_id"],
        unique=True,
    )
    op.create_index(
        "ix_lst_listings_store_status",
        "lst_listings",
        ["store_id", "status"],
    )
    # 供队列项复合外键校验「队列店铺 = Listing 店铺」。
    op.create_index(
        "ux_lst_listings_store_id",
        "lst_listings",
        ["store_id", "id"],
        unique=True,
    )

    op.create_table(
        "lst_listing_versions",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        # 只追加触发器会拦截级联删除，版本表与 Listing 用 RESTRICT。
        sa.Column(
            "listing_id",
            sa.Uuid(),
            sa.ForeignKey("lst_listings.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("changed_by_kind", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("version > 0", name="lst_listing_versions_version_positive"),
    )
    op.create_index(
        "ux_lst_listing_versions_listing_version",
        "lst_listing_versions",
        ["listing_id", "version"],
        unique=True,
    )
    op.execute(
        """
        CREATE TRIGGER lst_listing_versions_append_only
        BEFORE UPDATE OR DELETE ON lst_listing_versions
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation()
        """
    )

    op.create_table(
        "lst_prechecks",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "items",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            _in_list("target_type", ("listing", "publish")),
            name="lst_prechecks_target_type_values",
        ),
        sa.CheckConstraint("version > 0", name="lst_prechecks_version_positive"),
        sa.CheckConstraint(
            "jsonb_typeof(items) = 'array'",
            name="lst_prechecks_items_array",
        ),
    )
    op.create_index(
        "ux_lst_prechecks_target_version",
        "lst_prechecks",
        ["target_type", "target_id", "version"],
        unique=True,
    )

    op.create_table(
        "lst_category_maps",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("internal_path", sa.Text(), nullable=False),
        sa.Column("platform_leaf", sa.Text(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ux_lst_category_maps_path",
        "lst_category_maps",
        ["internal_path"],
        unique=True,
    )

    op.create_table(
        "lst_queue_items",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        # 复合外键保证队列项店铺与 Listing 店铺一致（跨店残留 = 缺陷）。
        sa.ForeignKeyConstraint(
            ["store_id", "listing_id"],
            ["lst_listings.store_id", "lst_listings.id"],
            ondelete="RESTRICT",
            name="lst_queue_items_store_listing_fkey",
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("interval_sec", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in_list("status", QUEUE_STATUSES), name="lst_queue_items_status_values"),
        sa.CheckConstraint(_in_list("interval_sec", INTERVALS), name="lst_queue_items_interval_values"),
        sa.CheckConstraint("attempts >= 0 AND attempts <= 2", name="lst_queue_items_attempts_limit"),
        sa.CheckConstraint("seq > 0", name="lst_queue_items_seq_positive"),
    )
    op.create_index("ix_lst_queue_items_store_seq", "lst_queue_items", ["store_id", "seq"])
    # 「在队」才唯一：失败/已上架/暂停的旧队列项不挡重新入队。
    op.execute(
        """
        CREATE UNIQUE INDEX ux_lst_queue_items_in_queue
        ON lst_queue_items (listing_id)
        WHERE status IN ('queued', 'uploading')
        """
    )
    # 按店串行：同一店铺同一时刻只允许一个上传中。
    op.create_index(
        "ux_lst_queue_items_store_uploading",
        "lst_queue_items",
        ["store_id"],
        unique=True,
        postgresql_where=sa.text("status = 'uploading'"),
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS lst_listing_versions_append_only ON lst_listing_versions")
    op.drop_table("lst_queue_items")
    op.drop_table("lst_category_maps")
    op.drop_table("lst_prechecks")
    op.drop_table("lst_listing_versions")
    op.drop_table("lst_listings")
