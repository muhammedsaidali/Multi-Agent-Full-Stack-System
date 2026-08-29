"""Expand workspace authorization roles.

Revision ID: 0011_workspace_roles
Revises: 0010_agent_run_retrieval
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_workspace_roles"
down_revision: str | None = "0010_agent_run_retrieval"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add administrator and read-only roles without mutating historical migrations."""

    op.execute("CREATE TYPE workspace_role_v2 AS ENUM ('OWNER', 'ADMIN', 'MEMBER', 'VIEWER')")
    op.execute(
        "ALTER TABLE workspace_members ALTER COLUMN role TYPE workspace_role_v2 "
        "USING role::text::workspace_role_v2"
    )
    op.execute("DROP TYPE workspace_role")
    op.execute("ALTER TYPE workspace_role_v2 RENAME TO workspace_role")


def downgrade() -> None:
    """Map expanded roles to member and restore the original role type."""

    op.execute("UPDATE workspace_members SET role = 'MEMBER' WHERE role IN ('ADMIN', 'VIEWER')")
    op.execute("CREATE TYPE workspace_role_v1 AS ENUM ('OWNER', 'MEMBER')")
    op.execute(
        "ALTER TABLE workspace_members ALTER COLUMN role TYPE workspace_role_v1 "
        "USING role::text::workspace_role_v1"
    )
    op.execute("DROP TYPE workspace_role")
    op.execute("ALTER TYPE workspace_role_v1 RENAME TO workspace_role")
