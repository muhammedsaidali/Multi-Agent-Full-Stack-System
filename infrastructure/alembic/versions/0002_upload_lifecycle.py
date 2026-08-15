"""Add document-version upload lifecycle and workspace hash deduplication.

Revision ID: 0002_upload_lifecycle
Revises: 0001_initial_persistence
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_upload_lifecycle"
down_revision: str | None = "0001_initial_persistence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

upload_status = postgresql.ENUM(
    "PENDING",
    "UPLOADED",
    "PROCESSING",
    "READY",
    "FAILED",
    "DELETED",
    name="upload_status",
    create_type=False,
)


def upgrade() -> None:
    """Add upload metadata, lifecycle state, and workspace-level deduplication."""

    upload_status.create(op.get_bind(), checkfirst=False)
    op.add_column(
        "document_versions",
        sa.Column("original_filename", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("media_type", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column(
            "upload_status",
            upload_status,
            server_default="PENDING",
            nullable=False,
        ),
    )
    op.create_unique_constraint(
        "uq_document_versions_workspace_id_sha256",
        "document_versions",
        ["workspace_id", "sha256"],
    )


def downgrade() -> None:
    """Remove upload lifecycle fields, constraint, and custom enum."""

    op.drop_constraint(
        "uq_document_versions_workspace_id_sha256",
        "document_versions",
        type_="unique",
    )
    op.drop_column("document_versions", "upload_status")
    op.drop_column("document_versions", "media_type")
    op.drop_column("document_versions", "original_filename")
    upload_status.drop(op.get_bind(), checkfirst=False)
