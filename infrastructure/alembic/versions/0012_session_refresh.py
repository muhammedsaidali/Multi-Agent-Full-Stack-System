"""Add rotating refresh credentials to authentication sessions.

Revision ID: 0012_session_refresh
Revises: 0011_workspace_roles
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_session_refresh"
down_revision: str | None = "0011_workspace_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add digest-only refresh credentials without invalidating legacy sessions."""

    op.add_column("auth_sessions", sa.Column("refresh_token_hash", sa.String(64)))
    op.add_column("auth_sessions", sa.Column("refresh_expires_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_auth_sessions_refresh_token_hash_sha256",
        "auth_sessions",
        "refresh_token_hash IS NULL OR char_length(refresh_token_hash) = 64",
    )
    op.create_unique_constraint(
        "uq_auth_sessions_refresh_token_hash",
        "auth_sessions",
        ["refresh_token_hash"],
    )
    op.create_index(
        "ix_auth_sessions_refresh_expires_at_revoked_at",
        "auth_sessions",
        ["refresh_expires_at", "revoked_at"],
    )


def downgrade() -> None:
    """Remove refresh credentials while retaining access sessions."""

    op.drop_index("ix_auth_sessions_refresh_expires_at_revoked_at", table_name="auth_sessions")
    op.drop_constraint(
        "uq_auth_sessions_refresh_token_hash",
        "auth_sessions",
        type_="unique",
    )
    op.drop_constraint(
        "ck_auth_sessions_refresh_token_hash_sha256",
        "auth_sessions",
        type_="check",
    )
    op.drop_column("auth_sessions", "refresh_expires_at")
    op.drop_column("auth_sessions", "refresh_token_hash")
