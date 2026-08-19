"""Add traceable, confidence-aware multimodal asset metadata.

Revision ID: 0005_multimodal_processing
Revises: 0004_document_processing
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_multimodal_processing"
down_revision: str | None = "0004_document_processing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

visual_asset_type = postgresql.ENUM(
    "PHOTOGRAPH",
    "SCREENSHOT",
    "CHART",
    "TABLE",
    "DIAGRAM",
    "PDF_IMAGE",
    name="visual_asset_type",
    create_type=False,
)
visual_processing_status = postgresql.ENUM(
    "PENDING",
    "READY",
    "LOW_CONFIDENCE",
    "UNREADABLE",
    "FAILED",
    name="visual_processing_status",
    create_type=False,
)
legacy_asset_kind = postgresql.ENUM(
    "SOURCE",
    "PAGE_IMAGE",
    "FIGURE",
    "TABLE",
    "OTHER",
    name="asset_kind_legacy",
    create_type=False,
)


def upgrade() -> None:
    """Add exact asset-page ownership and durable visual enrichment records."""

    visual_asset_type.create(op.get_bind(), checkfirst=False)
    visual_processing_status.create(op.get_bind(), checkfirst=False)
    op.execute("ALTER TYPE asset_kind ADD VALUE IF NOT EXISTS 'THUMBNAIL'")

    op.drop_constraint(
        "fk_assets_workspace_id_document_pages",
        "assets",
        type_="foreignkey",
    )
    op.create_unique_constraint(
        "uq_assets_workspace_version_id",
        "assets",
        ["workspace_id", "document_version_id", "id"],
    )
    op.create_check_constraint(
        "ck_assets_sha256_length",
        "assets",
        "char_length(sha256) = 64",
    )
    op.create_foreign_key(
        "fk_assets_workspace_id_document_pages",
        "assets",
        "document_pages",
        ["workspace_id", "document_version_id", "document_page_id"],
        ["workspace_id", "document_version_id", "id"],
        ondelete="CASCADE",
    )

    op.create_table(
        "visual_assets",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("document_page_id", sa.Uuid(), nullable=True),
        sa.Column("original_asset_id", sa.Uuid(), nullable=False),
        sa.Column("thumbnail_asset_id", sa.Uuid(), nullable=True),
        sa.Column("visual_type", visual_asset_type, nullable=False),
        sa.Column("status", visual_processing_status, nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("media_type", sa.String(length=255), nullable=False),
        sa.Column("width_pixels", sa.Integer(), nullable=True),
        sa.Column("height_pixels", sa.Integer(), nullable=True),
        sa.Column("ocr_text", sa.Text(), nullable=False),
        sa.Column("vision_description", sa.Text(), nullable=True),
        sa.Column("structured_output", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("image_embedding", sa.JSON(), nullable=True),
        sa.Column("text_embedding", sa.JSON(), nullable=True),
        sa.Column("processor_version", sa.String(length=100), nullable=False),
        sa.Column("vision_model_version", sa.String(length=255), nullable=True),
        sa.Column("ocr_model_version", sa.String(length=255), nullable=True),
        sa.Column("image_embedding_model_version", sa.String(length=255), nullable=True),
        sa.Column("text_embedding_model_version", sa.String(length=255), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(sha256) = 64",
            name="ck_visual_assets_sha256_length",
        ),
        sa.CheckConstraint(
            "width_pixels IS NULL OR width_pixels > 0",
            name="ck_visual_assets_width_positive",
        ),
        sa.CheckConstraint(
            "height_pixels IS NULL OR height_pixels > 0",
            name="ck_visual_assets_height_positive",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_visual_assets_confidence_range",
        ),
        sa.CheckConstraint(
            "thumbnail_asset_id IS NULL OR thumbnail_asset_id <> original_asset_id",
            name="ck_visual_assets_thumbnail_distinct",
        ),
        sa.CheckConstraint(
            "failure_reason IS NULL OR char_length(trim(failure_reason)) > 0",
            name="ck_visual_assets_failure_reason_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            name="fk_visual_assets_workspace_id_document_versions",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id"],
            [
                "document_pages.workspace_id",
                "document_pages.document_version_id",
                "document_pages.id",
            ],
            name="fk_visual_assets_workspace_id_document_pages",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "original_asset_id"],
            ["assets.workspace_id", "assets.document_version_id", "assets.id"],
            name="fk_visual_assets_original_asset",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "thumbnail_asset_id"],
            ["assets.workspace_id", "assets.document_version_id", "assets.id"],
            name="fk_visual_assets_thumbnail_asset",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_visual_assets"),
        sa.UniqueConstraint(
            "workspace_id",
            "id",
            name="uq_visual_assets_workspace_id",
        ),
    )
    op.create_index(
        "ix_visual_assets_workspace_id_sha256",
        "visual_assets",
        ["workspace_id", "sha256"],
    )
    op.create_index(
        "ix_visual_assets_workspace_id_document_version_id",
        "visual_assets",
        ["workspace_id", "document_version_id"],
    )
    op.create_index(
        "ix_visual_assets_workspace_id_status",
        "visual_assets",
        ["workspace_id", "status"],
    )


def downgrade() -> None:
    """Remove multimodal metadata and restore the Phase 06 asset relationship."""

    op.drop_index("ix_visual_assets_workspace_id_status", table_name="visual_assets")
    op.drop_index(
        "ix_visual_assets_workspace_id_document_version_id",
        table_name="visual_assets",
    )
    op.drop_index("ix_visual_assets_workspace_id_sha256", table_name="visual_assets")
    op.drop_table("visual_assets")

    op.drop_constraint(
        "fk_assets_workspace_id_document_pages",
        "assets",
        type_="foreignkey",
    )
    op.drop_constraint("ck_assets_sha256_length", "assets", type_="check")
    op.drop_constraint("uq_assets_workspace_version_id", "assets", type_="unique")
    op.create_foreign_key(
        "fk_assets_workspace_id_document_pages",
        "assets",
        "document_pages",
        ["workspace_id", "document_page_id"],
        ["workspace_id", "id"],
        ondelete="CASCADE",
    )

    visual_processing_status.drop(op.get_bind(), checkfirst=False)
    visual_asset_type.drop(op.get_bind(), checkfirst=False)
    op.execute("ALTER TYPE asset_kind RENAME TO asset_kind_current")
    legacy_asset_kind.create(op.get_bind(), checkfirst=False)
    op.execute(
        """
        ALTER TABLE assets
        ALTER COLUMN kind TYPE asset_kind_legacy
        USING (
            CASE kind::text
                WHEN 'THUMBNAIL' THEN 'OTHER'
                ELSE kind::text
            END
        )::asset_kind_legacy
        """
    )
    op.execute("DROP TYPE asset_kind_current")
    op.execute("ALTER TYPE asset_kind_legacy RENAME TO asset_kind")
