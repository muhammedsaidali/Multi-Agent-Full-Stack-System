"""Add page metadata and exact parent-child chunk traceability.

Revision ID: 0004_document_processing
Revises: 0003_ingestion_lifecycle
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_document_processing"
down_revision: str | None = "0003_ingestion_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

page_extraction_method = postgresql.ENUM(
    "TEXT",
    "OCR",
    "EMPTY",
    name="page_extraction_method",
    create_type=False,
)


def _add_page_metadata() -> None:
    page_extraction_method.create(op.get_bind(), checkfirst=False)
    op.add_column("document_pages", sa.Column("normalized_text", sa.Text(), nullable=True))
    op.add_column("document_pages", sa.Column("width_points", sa.Float(), nullable=True))
    op.add_column("document_pages", sa.Column("height_points", sa.Float(), nullable=True))
    op.add_column(
        "document_pages",
        sa.Column("extraction_method", page_extraction_method, nullable=True),
    )
    op.add_column(
        "document_pages",
        sa.Column("text_length", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("document_pages", sa.Column("text_sha256", sa.String(length=64), nullable=True))
    op.add_column(
        "document_pages",
        sa.Column("parser_version", sa.String(length=100), server_default="legacy", nullable=False),
    )
    op.execute(
        """
        UPDATE document_pages
        SET normalized_text = COALESCE(raw_text, ''),
            extraction_method = CASE
                WHEN char_length(trim(COALESCE(raw_text, ''))) = 0 THEN 'EMPTY'
                ELSE 'TEXT'
            END::page_extraction_method,
            text_length = char_length(COALESCE(raw_text, '')),
            text_sha256 = repeat('0', 64)
        """
    )
    op.alter_column("document_pages", "normalized_text", nullable=False)
    op.alter_column("document_pages", "extraction_method", nullable=False)
    op.alter_column("document_pages", "text_sha256", nullable=False)
    op.alter_column("document_pages", "text_length", server_default=None)
    op.alter_column("document_pages", "parser_version", server_default=None)
    op.create_unique_constraint(
        "uq_document_pages_workspace_id_document_version_id_id",
        "document_pages",
        ["workspace_id", "document_version_id", "id"],
    )
    op.create_check_constraint(
        "ck_document_pages_width_positive",
        "document_pages",
        "width_points IS NULL OR width_points > 0",
    )
    op.create_check_constraint(
        "ck_document_pages_height_positive",
        "document_pages",
        "height_points IS NULL OR height_points > 0",
    )
    op.create_check_constraint(
        "ck_document_pages_text_length_nonnegative",
        "document_pages",
        "text_length >= 0",
    )
    op.create_check_constraint(
        "ck_document_pages_text_sha256_length",
        "document_pages",
        "char_length(text_sha256) = 64",
    )


def _create_parent_chunks() -> None:
    op.create_table(
        "document_parent_chunks",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("document_page_id", sa.Uuid(), nullable=False),
        sa.Column("stable_id", sa.String(length=64), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=True),
        sa.Column("end_offset", sa.Integer(), nullable=True),
        sa.Column("parser_version", sa.String(length=100), nullable=False),
        sa.Column("chunker_version", sa.String(length=100), nullable=False),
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
            "ordinal >= 0",
            name="ck_document_parent_chunks_ordinal_nonnegative",
        ),
        sa.CheckConstraint(
            "char_length(content) > 0",
            name="ck_document_parent_chunks_content_not_empty",
        ),
        sa.CheckConstraint(
            "char_length(stable_id) = 64",
            name="ck_document_parent_chunks_stable_id_length",
        ),
        sa.CheckConstraint(
            "(start_offset IS NULL AND end_offset IS NULL) OR "
            "(start_offset >= 0 AND end_offset > start_offset)",
            name="ck_document_parent_chunks_offsets_valid",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id"],
            [
                "document_pages.workspace_id",
                "document_pages.document_version_id",
                "document_pages.id",
            ],
            name="fk_document_parent_chunks_workspace_id_document_pages",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_parent_chunks"),
        sa.UniqueConstraint(
            "workspace_id",
            "id",
            name="uq_document_parent_chunks_workspace_id",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "document_version_id",
            "document_page_id",
            "id",
            name="uq_document_parent_chunks_workspace_version_page_id",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "stable_id",
            name="uq_document_parent_chunks_stable_id",
        ),
        sa.UniqueConstraint(
            "document_page_id",
            "ordinal",
            name="uq_document_parent_chunks_page_ordinal",
        ),
    )
    op.create_index(
        "ix_document_parent_chunks_workspace_id_document_version_id",
        "document_parent_chunks",
        ["workspace_id", "document_version_id"],
    )


def _create_child_chunks() -> None:
    op.create_table(
        "document_child_chunks",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("document_page_id", sa.Uuid(), nullable=False),
        sa.Column("parent_chunk_id", sa.Uuid(), nullable=False),
        sa.Column("stable_id", sa.String(length=64), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=True),
        sa.Column("end_offset", sa.Integer(), nullable=True),
        sa.Column("parser_version", sa.String(length=100), nullable=False),
        sa.Column("chunker_version", sa.String(length=100), nullable=False),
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
            "ordinal >= 0",
            name="ck_document_child_chunks_ordinal_nonnegative",
        ),
        sa.CheckConstraint(
            "char_length(content) > 0",
            name="ck_document_child_chunks_content_not_empty",
        ),
        sa.CheckConstraint(
            "char_length(stable_id) = 64",
            name="ck_document_child_chunks_stable_id_length",
        ),
        sa.CheckConstraint(
            "(start_offset IS NULL AND end_offset IS NULL) OR "
            "(start_offset >= 0 AND end_offset > start_offset)",
            name="ck_document_child_chunks_offsets_valid",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id"],
            [
                "document_pages.workspace_id",
                "document_pages.document_version_id",
                "document_pages.id",
            ],
            name="fk_document_child_chunks_workspace_id_document_pages",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id", "parent_chunk_id"],
            [
                "document_parent_chunks.workspace_id",
                "document_parent_chunks.document_version_id",
                "document_parent_chunks.document_page_id",
                "document_parent_chunks.id",
            ],
            name="fk_document_child_chunks_workspace_id_document_parent_chunks",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_child_chunks"),
        sa.UniqueConstraint(
            "workspace_id",
            "id",
            name="uq_document_child_chunks_workspace_id",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "stable_id",
            name="uq_document_child_chunks_stable_id",
        ),
        sa.UniqueConstraint(
            "parent_chunk_id",
            "ordinal",
            name="uq_document_child_chunks_parent_ordinal",
        ),
    )
    op.create_index(
        "ix_document_child_chunks_workspace_id_document_version_id",
        "document_child_chunks",
        ["workspace_id", "document_version_id"],
    )
    op.create_index(
        "ix_document_child_chunks_workspace_id_parent_chunk_id",
        "document_child_chunks",
        ["workspace_id", "parent_chunk_id"],
    )


def upgrade() -> None:
    """Add exact page metadata and enforced parent-child traceability."""

    _add_page_metadata()
    _create_parent_chunks()
    _create_child_chunks()


def downgrade() -> None:
    """Remove Phase 06 chunks and restore the original page schema."""

    op.drop_index(
        "ix_document_child_chunks_workspace_id_parent_chunk_id",
        table_name="document_child_chunks",
    )
    op.drop_index(
        "ix_document_child_chunks_workspace_id_document_version_id",
        table_name="document_child_chunks",
    )
    op.drop_table("document_child_chunks")
    op.drop_index(
        "ix_document_parent_chunks_workspace_id_document_version_id",
        table_name="document_parent_chunks",
    )
    op.drop_table("document_parent_chunks")
    op.drop_constraint(
        "ck_document_pages_text_sha256_length",
        "document_pages",
        type_="check",
    )
    op.drop_constraint(
        "ck_document_pages_text_length_nonnegative",
        "document_pages",
        type_="check",
    )
    op.drop_constraint("ck_document_pages_height_positive", "document_pages", type_="check")
    op.drop_constraint("ck_document_pages_width_positive", "document_pages", type_="check")
    op.drop_constraint(
        "uq_document_pages_workspace_id_document_version_id_id",
        "document_pages",
        type_="unique",
    )
    op.drop_column("document_pages", "parser_version")
    op.drop_column("document_pages", "text_sha256")
    op.drop_column("document_pages", "text_length")
    op.drop_column("document_pages", "extraction_method")
    op.drop_column("document_pages", "height_points")
    op.drop_column("document_pages", "width_points")
    op.drop_column("document_pages", "normalized_text")
    page_extraction_method.drop(op.get_bind(), checkfirst=False)
