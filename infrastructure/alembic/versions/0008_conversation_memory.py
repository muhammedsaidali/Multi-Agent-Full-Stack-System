"""Add durable bounded conversation-memory records.

Revision ID: 0008_conversation_memory
Revises: 0007_grounded_citations
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0008_conversation_memory"
down_revision: str | None = "0007_grounded_citations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _identity_and_timestamps() -> tuple[sa.Column[Any], ...]:
    return (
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
    )


def upgrade() -> None:
    """Persist summaries, standalone rewrites, and exact message influences."""

    op.create_unique_constraint(
        "workspace_conversation_id",
        "messages",
        ["workspace_id", "conversation_id", "id"],
    )
    op.create_table(
        "conversation_summaries",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("first_sequence_number", sa.Integer(), nullable=False),
        sa.Column("last_sequence_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("source_message_ids", sa.JSON(), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=False),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "first_sequence_number > 0",
            name="ck_conversation_summaries_first_sequence_positive",
        ),
        sa.CheckConstraint(
            "last_sequence_number >= first_sequence_number",
            name="ck_conversation_summaries_sequence_range_valid",
        ),
        sa.CheckConstraint(
            "token_count > 0",
            name="ck_conversation_summaries_token_count_positive",
        ),
        sa.CheckConstraint(
            "char_length(trim(content)) > 0",
            name="ck_conversation_summaries_content_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            name="fk_conversation_summaries_workspace_id_conversations",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_conversation_summaries"),
        sa.UniqueConstraint(
            "workspace_id",
            "conversation_id",
            "id",
            name="uq_conversation_summaries_workspace_id",
        ),
        sa.UniqueConstraint(
            "conversation_id",
            "last_sequence_number",
            name="uq_conversation_summaries_conversation_id",
        ),
    )
    op.create_index(
        "ix_conversation_summaries_workspace_conversation_last_sequence",
        "conversation_summaries",
        ["workspace_id", "conversation_id", "last_sequence_number"],
    )

    op.create_table(
        "query_rewrites",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("source_message_id", sa.Uuid(), nullable=False),
        sa.Column("original_query", sa.Text(), nullable=False),
        sa.Column("standalone_query", sa.Text(), nullable=False),
        sa.Column("is_new_topic", sa.Boolean(), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=False),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "char_length(trim(original_query)) > 0",
            name="ck_query_rewrites_original_not_blank",
        ),
        sa.CheckConstraint(
            "char_length(trim(standalone_query)) > 0",
            name="ck_query_rewrites_standalone_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            name="fk_query_rewrites_workspace_id_conversations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id", "source_message_id"],
            ["messages.workspace_id", "messages.conversation_id", "messages.id"],
            name="fk_query_rewrites_workspace_id_messages",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_query_rewrites"),
        sa.UniqueConstraint(
            "workspace_id",
            "conversation_id",
            "id",
            name="uq_query_rewrites_workspace_id",
        ),
        sa.UniqueConstraint(
            "conversation_id",
            "source_message_id",
            name="uq_query_rewrites_conversation_id",
        ),
    )
    op.create_index(
        "ix_query_rewrites_workspace_conversation_source",
        "query_rewrites",
        ["workspace_id", "conversation_id", "source_message_id"],
    )

    op.create_table(
        "query_rewrite_influences",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("query_rewrite_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        *_identity_and_timestamps(),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id", "query_rewrite_id"],
            ["query_rewrites.workspace_id", "query_rewrites.conversation_id", "query_rewrites.id"],
            name="fk_query_rewrite_influences_workspace_id_query_rewrites",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id", "message_id"],
            ["messages.workspace_id", "messages.conversation_id", "messages.id"],
            name="fk_query_rewrite_influences_workspace_id_messages",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_query_rewrite_influences"),
        sa.UniqueConstraint(
            "query_rewrite_id",
            "message_id",
            name="uq_query_rewrite_influences_query_rewrite_id",
        ),
    )
    op.create_index(
        "ix_query_rewrite_influences_workspace_rewrite",
        "query_rewrite_influences",
        ["workspace_id", "query_rewrite_id"],
    )


def downgrade() -> None:
    """Remove Phase 10 memory records and the supporting message key."""

    op.drop_index(
        "ix_query_rewrite_influences_workspace_rewrite",
        table_name="query_rewrite_influences",
    )
    op.drop_table("query_rewrite_influences")
    op.drop_index(
        "ix_query_rewrites_workspace_conversation_source",
        table_name="query_rewrites",
    )
    op.drop_table("query_rewrites")
    op.drop_index(
        "ix_conversation_summaries_workspace_conversation_last_sequence",
        table_name="conversation_summaries",
    )
    op.drop_table("conversation_summaries")
    op.drop_constraint("workspace_conversation_id", "messages", type_="unique")
