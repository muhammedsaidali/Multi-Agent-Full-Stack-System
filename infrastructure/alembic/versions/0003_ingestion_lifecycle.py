"""Add durable asynchronous-ingestion lifecycle and version idempotency.

Revision ID: 0003_ingestion_lifecycle
Revises: 0002_upload_lifecycle
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_ingestion_lifecycle"
down_revision: str | None = "0002_upload_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ingestion_job_status = postgresql.ENUM(
    "QUEUED",
    "RUNNING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
    name="ingestion_job_status",
    create_type=False,
)
legacy_ingestion_job_status = postgresql.ENUM(
    "QUEUED",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    name="ingestion_job_status_legacy",
    create_type=False,
)
ingestion_stage = postgresql.ENUM(
    "QUEUED",
    "VALIDATING",
    "PARSING",
    "EXTRACTING",
    "CHUNKING",
    "EMBEDDING",
    "INDEXING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
    name="ingestion_stage",
    create_type=False,
)


def _upgrade_status_type() -> None:
    op.execute("ALTER TYPE ingestion_job_status RENAME TO ingestion_job_status_legacy")
    ingestion_job_status.create(op.get_bind(), checkfirst=False)
    op.execute(
        """
        ALTER TABLE ingestion_jobs
        ALTER COLUMN status TYPE ingestion_job_status
        USING (
            CASE status::text
                WHEN 'SUCCEEDED' THEN 'COMPLETED'
                ELSE status::text
            END
        )::ingestion_job_status
        """
    )
    op.execute("DROP TYPE ingestion_job_status_legacy")


def _downgrade_status_type() -> None:
    op.execute("ALTER TYPE ingestion_job_status RENAME TO ingestion_job_status_current")
    legacy_ingestion_job_status.create(op.get_bind(), checkfirst=False)
    op.execute(
        """
        ALTER TABLE ingestion_jobs
        ALTER COLUMN status TYPE ingestion_job_status_legacy
        USING (
            CASE status::text
                WHEN 'COMPLETED' THEN 'SUCCEEDED'
                WHEN 'CANCELLED' THEN 'FAILED'
                ELSE status::text
            END
        )::ingestion_job_status_legacy
        """
    )
    op.execute("DROP TYPE ingestion_job_status_current")
    op.execute("ALTER TYPE ingestion_job_status_legacy RENAME TO ingestion_job_status")


def upgrade() -> None:
    """Add stages, progress, cancellation, and exact-version job identity."""

    _upgrade_status_type()
    ingestion_stage.create(op.get_bind(), checkfirst=False)
    op.add_column(
        "ingestion_jobs",
        sa.Column("document_version_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        """
        UPDATE ingestion_jobs AS job
        SET document_version_id = version.id
        FROM documents AS document
        JOIN document_versions AS version
          ON version.workspace_id = document.workspace_id
         AND version.document_id = document.id
         AND version.version_number = document.current_version_number
        WHERE job.workspace_id = document.workspace_id
          AND job.document_id = document.id
        """
    )
    op.alter_column("ingestion_jobs", "document_version_id", nullable=False)
    op.add_column(
        "ingestion_jobs",
        sa.Column("stage", ingestion_stage, server_default="QUEUED", nullable=False),
    )
    op.add_column(
        "ingestion_jobs",
        sa.Column("progress_percent", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "ingestion_jobs",
        sa.Column("max_attempts", sa.Integer(), server_default="4", nullable=False),
    )
    op.add_column(
        "ingestion_jobs",
        sa.Column("failure_code", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "ingestion_jobs",
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "ingestion_jobs",
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_ingestion_jobs_progress_percent_range",
        "ingestion_jobs",
        "progress_percent >= 0 AND progress_percent <= 100",
    )
    op.create_check_constraint(
        "ck_ingestion_jobs_max_attempts_positive",
        "ingestion_jobs",
        "max_attempts > 0",
    )
    op.create_foreign_key(
        "fk_ingestion_jobs_workspace_id_document_versions",
        "ingestion_jobs",
        "document_versions",
        ["workspace_id", "document_version_id"],
        ["workspace_id", "id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_ingestion_jobs_workspace_id_document_version_id",
        "ingestion_jobs",
        ["workspace_id", "document_version_id"],
    )
    op.create_index(
        "ix_ingestion_jobs_workspace_id_stage",
        "ingestion_jobs",
        ["workspace_id", "stage"],
    )


def downgrade() -> None:
    """Remove asynchronous lifecycle fields and restore the original status type."""

    op.drop_index("ix_ingestion_jobs_workspace_id_stage", table_name="ingestion_jobs")
    op.drop_constraint(
        "uq_ingestion_jobs_workspace_id_document_version_id",
        "ingestion_jobs",
        type_="unique",
    )
    op.drop_constraint(
        "fk_ingestion_jobs_workspace_id_document_versions",
        "ingestion_jobs",
        type_="foreignkey",
    )
    op.drop_constraint(
        "ck_ingestion_jobs_max_attempts_positive",
        "ingestion_jobs",
        type_="check",
    )
    op.drop_constraint(
        "ck_ingestion_jobs_progress_percent_range",
        "ingestion_jobs",
        type_="check",
    )
    op.drop_column("ingestion_jobs", "heartbeat_at")
    op.drop_column("ingestion_jobs", "cancel_requested_at")
    op.drop_column("ingestion_jobs", "failure_code")
    op.drop_column("ingestion_jobs", "max_attempts")
    op.drop_column("ingestion_jobs", "progress_percent")
    op.drop_column("ingestion_jobs", "stage")
    op.drop_column("ingestion_jobs", "document_version_id")
    ingestion_stage.drop(op.get_bind(), checkfirst=False)
    _downgrade_status_type()
