"""Create the initial workspace-owned persistence schema.

Revision ID: 0001_initial_persistence
Revises: None
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_persistence"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

workspace_role = postgresql.ENUM("OWNER", "MEMBER", name="workspace_role", create_type=False)
document_status = postgresql.ENUM(
    "PENDING", "PROCESSING", "READY", "FAILED", name="document_status", create_type=False
)
asset_kind = postgresql.ENUM(
    "SOURCE", "PAGE_IMAGE", "FIGURE", "TABLE", "OTHER", name="asset_kind", create_type=False
)
ingestion_job_status = postgresql.ENUM(
    "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", name="ingestion_job_status", create_type=False
)
message_role = postgresql.ENUM(
    "SYSTEM", "USER", "ASSISTANT", "TOOL", name="message_role", create_type=False
)
agent_run_status = postgresql.ENUM(
    "PENDING",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "CANCELLED",
    name="agent_run_status",
    create_type=False,
)
agent_step_status = postgresql.ENUM(
    "PENDING",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "SKIPPED",
    name="agent_step_status",
    create_type=False,
)

ENUMS = (
    workspace_role,
    document_status,
    asset_kind,
    ingestion_job_status,
    message_role,
    agent_run_status,
    agent_step_status,
)


def _identity_and_timestamps() -> tuple[sa.Column[object], ...]:
    return (
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )


def upgrade() -> None:
    """Create all enums, tables, constraints, and indexes from an empty database."""

    bind = op.get_bind()
    for enum in ENUMS:
        enum.create(bind, checkfirst=False)

    op.create_table(
        "users",
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "char_length(trim(display_name)) > 0",
            name=op.f("ck_users_display_name_not_blank"),
        ),
        sa.CheckConstraint("char_length(trim(email)) > 0", name=op.f("ck_users_email_not_blank")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "workspaces",
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        *_identity_and_timestamps(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "char_length(trim(name)) > 0", name=op.f("ck_workspaces_name_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_workspaces_owner_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspaces")),
    )
    op.create_index(
        "ix_workspaces_owner_user_id_deleted_at",
        "workspaces",
        ["owner_user_id", "deleted_at"],
        unique=False,
    )
    op.create_table(
        "workspace_members",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", workspace_role, nullable=False),
        *_identity_and_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_workspace_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workspace_members_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_members")),
        sa.UniqueConstraint(
            "workspace_id", "user_id", name=op.f("uq_workspace_members_workspace_id")
        ),
    )
    op.create_index(
        op.f("ix_workspace_members_user_id"),
        "workspace_members",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_workspace_members_workspace_id"),
        "workspace_members",
        ["workspace_id"],
        unique=False,
    )
    op.create_table(
        "conversations",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        *_identity_and_timestamps(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "char_length(trim(title)) > 0", name=op.f("ck_conversations_title_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "created_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            name=op.f("fk_conversations_workspace_id_workspace_members"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversations")),
        sa.UniqueConstraint("workspace_id", "id", name=op.f("uq_conversations_workspace_id")),
    )
    op.create_index(
        "ix_conversations_workspace_id_deleted_at",
        "conversations",
        ["workspace_id", "deleted_at"],
        unique=False,
    )
    op.create_table(
        "documents",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("source_filename", sa.String(length=500), nullable=True),
        sa.Column("media_type", sa.String(length=255), nullable=True),
        sa.Column("status", document_status, nullable=False),
        sa.Column("current_version_number", sa.Integer(), nullable=False),
        *_identity_and_timestamps(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "char_length(trim(title)) > 0", name=op.f("ck_documents_title_not_blank")
        ),
        sa.CheckConstraint(
            "current_version_number >= 0", name=op.f("ck_documents_version_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "created_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            name=op.f("fk_documents_workspace_id_workspace_members"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
        sa.UniqueConstraint("workspace_id", "id", name=op.f("uq_documents_workspace_id")),
    )
    op.create_index(
        "ix_documents_workspace_id_deleted_at",
        "documents",
        ["workspace_id", "deleted_at"],
        unique=False,
    )
    op.create_table(
        "document_versions",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(length=1024), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        *_identity_and_timestamps(),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_document_versions_size_nonnegative")),
        sa.CheckConstraint(
            "version_number > 0", name=op.f("ck_document_versions_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name=op.f("fk_document_versions_workspace_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_versions")),
        sa.UniqueConstraint(
            "document_id", "version_number", name=op.f("uq_document_versions_document_id")
        ),
        sa.UniqueConstraint("workspace_id", "id", name=op.f("uq_document_versions_workspace_id")),
    )
    op.create_index(
        "ix_document_versions_workspace_id_document_id",
        "document_versions",
        ["workspace_id", "document_id"],
        unique=False,
    )
    op.create_table(
        "ingestion_jobs",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("status", ingestion_job_status, nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "attempt_count >= 0", name=op.f("ck_ingestion_jobs_attempt_count_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name=op.f("fk_ingestion_jobs_workspace_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "requested_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            name=op.f("fk_ingestion_jobs_workspace_id_workspace_members"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_jobs")),
    )
    op.create_index(
        "ix_ingestion_jobs_workspace_id_status",
        "ingestion_jobs",
        ["workspace_id", "status"],
        unique=False,
    )
    op.create_table(
        "messages",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("role", message_role, nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=True),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "char_length(trim(content)) > 0", name=op.f("ck_messages_content_not_blank")
        ),
        sa.CheckConstraint("sequence_number > 0", name=op.f("ck_messages_sequence_positive")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            name=op.f("fk_messages_workspace_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_messages")),
        sa.UniqueConstraint(
            "conversation_id", "sequence_number", name=op.f("uq_messages_conversation_id")
        ),
        sa.UniqueConstraint("workspace_id", "id", name=op.f("uq_messages_workspace_id")),
    )
    op.create_index(
        "ix_messages_workspace_id_conversation_id",
        "messages",
        ["workspace_id", "conversation_id"],
        unique=False,
    )
    op.create_table(
        "agent_runs",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("triggered_by_message_id", sa.Uuid(), nullable=True),
        sa.Column("status", agent_run_status, nullable=False),
        sa.Column("graph_version", sa.String(length=100), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "char_length(trim(graph_version)) > 0",
            name=op.f("ck_agent_runs_graph_version_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            name=op.f("fk_agent_runs_workspace_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "triggered_by_message_id"],
            ["messages.workspace_id", "messages.id"],
            name=op.f("fk_agent_runs_workspace_id_messages"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_runs")),
        sa.UniqueConstraint("workspace_id", "id", name=op.f("uq_agent_runs_workspace_id")),
    )
    op.create_index(
        "ix_agent_runs_workspace_id_status",
        "agent_runs",
        ["workspace_id", "status"],
        unique=False,
    )
    op.create_table(
        "document_pages",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("page_metadata", sa.JSON(), nullable=False),
        *_identity_and_timestamps(),
        sa.CheckConstraint("page_number > 0", name=op.f("ck_document_pages_page_number_positive")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            name=op.f("fk_document_pages_workspace_id_document_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_pages")),
        sa.UniqueConstraint(
            "document_version_id",
            "page_number",
            name=op.f("uq_document_pages_document_version_id"),
        ),
        sa.UniqueConstraint("workspace_id", "id", name=op.f("uq_document_pages_workspace_id")),
    )
    op.create_index(
        "ix_document_pages_workspace_id_document_version_id",
        "document_pages",
        ["workspace_id", "document_version_id"],
        unique=False,
    )
    op.create_table(
        "feedback",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        *_identity_and_timestamps(),
        sa.CheckConstraint("rating IN (-1, 1)", name=op.f("ck_feedback_rating_allowed")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            name=op.f("fk_feedback_workspace_id_messages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            name=op.f("fk_feedback_workspace_id_workspace_members"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feedback")),
        sa.UniqueConstraint("message_id", "user_id", name=op.f("uq_feedback_message_id")),
    )
    op.create_index(
        "ix_feedback_workspace_id_message_id",
        "feedback",
        ["workspace_id", "message_id"],
        unique=False,
    )
    op.create_table(
        "agent_steps",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("agent_run_id", sa.Uuid(), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", agent_step_status, nullable=False),
        sa.Column("input_payload", sa.JSON(), nullable=False),
        sa.Column("output_payload", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "char_length(trim(name)) > 0", name=op.f("ck_agent_steps_name_not_blank")
        ),
        sa.CheckConstraint("sequence_number > 0", name=op.f("ck_agent_steps_sequence_positive")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "agent_run_id"],
            ["agent_runs.workspace_id", "agent_runs.id"],
            name=op.f("fk_agent_steps_workspace_id_agent_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_steps")),
        sa.UniqueConstraint(
            "agent_run_id", "sequence_number", name=op.f("uq_agent_steps_agent_run_id")
        ),
    )
    op.create_index(
        "ix_agent_steps_workspace_id_agent_run_id",
        "agent_steps",
        ["workspace_id", "agent_run_id"],
        unique=False,
    )
    op.create_table(
        "assets",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("document_page_id", sa.Uuid(), nullable=True),
        sa.Column("kind", asset_kind, nullable=False),
        sa.Column("object_key", sa.String(length=1024), nullable=False),
        sa.Column("media_type", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        *_identity_and_timestamps(),
        sa.CheckConstraint(
            "char_length(trim(object_key)) > 0", name=op.f("ck_assets_object_key_not_blank")
        ),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_assets_size_nonnegative")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_page_id"],
            ["document_pages.workspace_id", "document_pages.id"],
            name=op.f("fk_assets_workspace_id_document_pages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            name=op.f("fk_assets_workspace_id_document_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assets")),
        sa.UniqueConstraint("workspace_id", "id", name=op.f("uq_assets_workspace_id")),
    )
    op.create_index(
        "ix_assets_workspace_id_document_version_id",
        "assets",
        ["workspace_id", "document_version_id"],
        unique=False,
    )
    op.create_table(
        "citations",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("document_page_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("quoted_text", sa.Text(), nullable=True),
        sa.Column("locator", sa.JSON(), nullable=False),
        *_identity_and_timestamps(),
        sa.CheckConstraint("ordinal > 0", name=op.f("ck_citations_ordinal_positive")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "asset_id"],
            ["assets.workspace_id", "assets.id"],
            name=op.f("fk_citations_workspace_id_assets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_page_id"],
            ["document_pages.workspace_id", "document_pages.id"],
            name=op.f("fk_citations_workspace_id_document_pages"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            name=op.f("fk_citations_workspace_id_messages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_citations")),
        sa.UniqueConstraint("message_id", "ordinal", name=op.f("uq_citations_message_id")),
    )
    op.create_index(
        "ix_citations_workspace_id_message_id",
        "citations",
        ["workspace_id", "message_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove every initial table and PostgreSQL enum without residue."""

    for table_name in (
        "citations",
        "assets",
        "agent_steps",
        "feedback",
        "document_pages",
        "agent_runs",
        "messages",
        "ingestion_jobs",
        "document_versions",
        "documents",
        "conversations",
        "workspace_members",
        "workspaces",
        "users",
    ):
        op.drop_table(table_name)

    bind = op.get_bind()
    for enum in reversed(ENUMS):
        enum.drop(bind, checkfirst=False)
