"""Link retrieval diagnostics to their agent run.

Revision ID: 0010_agent_run_retrieval
Revises: 0009_authentication
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_agent_run_retrieval"
down_revision: str | None = "0009_authentication"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add a nullable run link so standalone retrieval remains supported."""

    op.add_column("retrieval_events", sa.Column("agent_run_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_retrieval_events_workspace_id_agent_runs",
        "retrieval_events",
        "agent_runs",
        ["workspace_id", "agent_run_id"],
        ["workspace_id", "id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_retrieval_events_workspace_id_agent_run_created_at",
        "retrieval_events",
        ["workspace_id", "agent_run_id", "created_at"],
    )


def downgrade() -> None:
    """Remove the run association without deleting retrieval diagnostics."""

    op.drop_index(
        "ix_retrieval_events_workspace_id_agent_run_created_at",
        table_name="retrieval_events",
    )
    op.drop_constraint(
        "fk_retrieval_events_workspace_id_agent_runs",
        "retrieval_events",
        type_="foreignkey",
    )
    op.drop_column("retrieval_events", "agent_run_id")
