"""B1 货盘与档案：src_* 四张 + prd_* 四张

Revision ID: 0002_b1_sourcing
Revises: 0001_core_baseline
Create Date: 2026-12-01
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_b1_sourcing"
down_revision = "0001_core_baseline"
branch_labels = None
depends_on = None

WORKSPACE_DEFAULT = sa.text("'00000000-0000-0000-0000-000000000001'::uuid")
UUID_PK = sa.text("gen_random_uuid()")

CANDIDATE_DECISIONS = ("to_compare", "focus", "backup", "not_adopted", "converted")
PRODUCT_STATUSES = (
    "draft",
    "completed",
    "ready",
    "locked",
    "listed",
    "archived",
    "rejected",
)
IMPORT_STATUSES = ("preview", "committed")

# R-08：只数类目必填项；部分类目加包装数量 / 承重。
CATEGORY_TEMPLATES = (
    ("家居收纳", ["title", "cost_cents", "weight_g", "dimensions", "category_code", "main_image", "load_bearing_kg"]),
    ("汽车用品", ["title", "cost_cents", "weight_g", "dimensions", "category_code", "main_image", "load_bearing_kg"]),
    ("厨房用品", ["title", "cost_cents", "weight_g", "dimensions", "category_code", "main_image", "package_qty"]),
    ("宠物用品", ["title", "cost_cents", "weight_g", "dimensions", "category_code", "main_image", "package_qty"]),
    ("户外用品", ["title", "cost_cents", "weight_g", "dimensions", "category_code", "main_image", "load_bearing_kg"]),
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    ]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "src_suppliers",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("rebuy_rate", sa.Numeric(5, 4), nullable=True),
        sa.Column("rating", sa.Numeric(3, 2), nullable=True),
        sa.Column("ship_48h", sa.Boolean(), nullable=True),
        sa.Column("dropship", sa.Boolean(), nullable=True),
        sa.Column("cross_border", sa.Boolean(), nullable=True),
        sa.Column("score", sa.Numeric(4, 1), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("btrim(name) <> ''", name="src_suppliers_name_nonempty"),
        sa.CheckConstraint(
            "rebuy_rate IS NULL OR rebuy_rate BETWEEN 0 AND 1",
            name="src_suppliers_rebuy_range",
        ),
        sa.CheckConstraint(
            "rating IS NULL OR rating BETWEEN 0 AND 5",
            name="src_suppliers_rating_range",
        ),
        sa.CheckConstraint(
            "score IS NULL OR score BETWEEN 0 AND 100",
            name="src_suppliers_score_range",
        ),
    )
    op.create_index(
        "ux_src_suppliers_name_lower",
        "src_suppliers",
        [sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "src_categories",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column(
            "required_fields",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index(
        "ux_src_categories_platform_path",
        "src_categories",
        ["platform", "path"],
        unique=True,
    )

    op.create_table(
        "src_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("workspace_id", sa.Uuid(), nullable=False, server_default=WORKSPACE_DEFAULT),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column(
            "supplier_id",
            sa.Uuid(),
            sa.ForeignKey("src_suppliers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decision", sa.Text(), nullable=False, server_default="to_compare"),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        *_timestamps(),
        sa.CheckConstraint(_in_list("decision", CANDIDATE_DECISIONS), name="src_candidates_decision_values"),
        sa.CheckConstraint(
            "external_id IS NULL OR external_id ~ '^[0-9]{5,20}$'",
            name="src_candidates_external_id_format",
        ),
        sa.CheckConstraint("btrim(title) <> ''", name="src_candidates_title_nonempty"),
    )
    op.create_index(
        "ux_src_candidates_identity",
        "src_candidates",
        ["workspace_id", "source_type", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.create_index(
        "ix_src_candidates_decision_updated",
        "src_candidates",
        ["decision", sa.text("updated_at DESC")],
    )

    op.create_table(
        "src_import_batches",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("workspace_id", sa.Uuid(), nullable=False, server_default=WORKSPACE_DEFAULT),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="preview"),
        sa.Column(
            "counts",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{\"added\": 0, \"updated\": 0, \"skipped\": 0, \"failed\": 0}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(_in_list("status", IMPORT_STATUSES), name="src_import_batches_status_values"),
    )
    op.create_index(
        "ix_src_import_batches_fingerprint",
        "src_import_batches",
        ["fingerprint"],
    )

    op.create_table(
        "prd_products",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column("workspace_id", sa.Uuid(), nullable=False, server_default=WORKSPACE_DEFAULT),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column(
            "category_id",
            sa.Uuid(),
            sa.ForeignKey("src_categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("origin", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(_in_list("status", PRODUCT_STATUSES), name="prd_products_status_values"),
        sa.CheckConstraint("btrim(title) <> ''", name="prd_products_title_nonempty"),
    )
    op.create_index(
        "ix_prd_products_status_updated",
        "prd_products",
        ["status", sa.text("updated_at DESC")],
    )
    op.create_index("ix_prd_products_category", "prd_products", ["category_id"])
    op.execute(
        "CREATE INDEX ix_prd_products_title_trgm ON prd_products "
        "USING gin (title gin_trgm_ops)"
    )

    op.create_table(
        "prd_field_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field_key", sa.Text(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(3, 2), nullable=True),
        sa.Column("value_path", sa.Text(), nullable=True),
        sa.Column("value_raw", sa.Text(), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("is_missing", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence BETWEEN 0 AND 1",
            name="prd_field_evidence_confidence_range",
        ),
    )
    op.create_index(
        "ix_prd_field_evidence_lookup",
        "prd_field_evidence",
        ["product_id", "field_key", sa.text("collected_at DESC")],
    )

    op.create_table(
        "prd_assets",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "file_id",
            sa.Uuid(),
            sa.ForeignKey("core_files.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("sort_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("license_note", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("btrim(license_note) <> ''", name="prd_assets_license_note_required"),
        sa.CheckConstraint("sort_no >= 0", name="prd_assets_sort_nonnegative"),
    )
    op.create_index(
        "ux_prd_assets_product_fingerprint",
        "prd_assets",
        ["product_id", "fingerprint"],
        unique=True,
    )

    op.create_table(
        "prd_variants",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=UUID_PK),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("prd_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("variant_name", sa.Text(), nullable=False),
        sa.Column("merchant_sku", sa.Text(), nullable=True),
        sa.Column("stock", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("price_cents", sa.BigInteger(), nullable=False),
        sa.Column("promo_price_cents", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("stock >= 0", name="prd_variants_stock_nonnegative"),
        sa.CheckConstraint("price_cents >= 0", name="prd_variants_price_nonnegative"),
        sa.CheckConstraint(
            "promo_price_cents IS NULL OR promo_price_cents >= 0",
            name="prd_variants_promo_nonnegative",
        ),
    )
    op.create_index("ix_prd_variants_product", "prd_variants", ["product_id"])

    # 证据只追加：复用 B0 的 forbid_mutation()。
    op.execute(
        """
        CREATE TRIGGER prd_field_evidence_append_only
        BEFORE UPDATE OR DELETE ON prd_field_evidence
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation()
        """
    )

    # 变体上限 20：规则层先拒，数据库兜底。
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_variant_limit() RETURNS trigger AS $$
        BEGIN
            IF (SELECT count(*) FROM prd_variants WHERE product_id = NEW.product_id) >= 20 THEN
                RAISE EXCEPTION 'variant_limit_exceeded: 最多 20 个变体';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER prd_variants_limit
        BEFORE INSERT ON prd_variants
        FOR EACH ROW EXECUTE FUNCTION enforce_variant_limit()
        """
    )

    # 五类类目模板：按（平台, 路径）幂等插入。
    for path, fields in CATEGORY_TEMPLATES:
        op.execute(
            sa.text(
                """
                INSERT INTO src_categories (platform, path, required_fields)
                VALUES ('generic', :path, CAST(:fields AS jsonb))
                ON CONFLICT (platform, path) DO NOTHING
                """
            ).bindparams(path=path, fields=json.dumps(fields, ensure_ascii=False))
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS prd_variants_limit ON prd_variants")
    op.execute("DROP FUNCTION IF EXISTS enforce_variant_limit()")
    op.execute("DROP TRIGGER IF EXISTS prd_field_evidence_append_only ON prd_field_evidence")

    op.drop_table("prd_variants")
    op.drop_table("prd_assets")
    op.drop_table("prd_field_evidence")
    op.drop_table("prd_products")
    op.drop_table("src_import_batches")
    op.drop_table("src_candidates")
    op.drop_table("src_categories")
    op.drop_table("src_suppliers")
