"""Allow citations to target a retained image when no document page exists.

Revision ID: 0007_grounded_citations
Revises: 0006_retrieval_diagnostics
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_grounded_citations"
down_revision: str | None = "0006_retrieval_diagnostics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Support either a page locator or retained-asset locator per citation."""

    op.alter_column(
        "citations",
        "document_page_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.create_check_constraint(
        "source_present",
        "citations",
        "document_page_id IS NOT NULL OR asset_id IS NOT NULL",
    )


def downgrade() -> None:
    """Restore mandatory page citations when no asset-only records exist."""

    op.execute(
        sa.text(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM citations WHERE document_page_id IS NULL) THEN "
            "RAISE EXCEPTION 'cannot downgrade while asset-only citations exist'; "
            "END IF; END $$;"
        )
    )
    op.drop_constraint("source_present", "citations", type_="check")
    op.alter_column(
        "citations",
        "document_page_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
