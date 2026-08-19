"""Add durable retrieval events and ordered candidate diagnostics.

Revision ID: 0006_retrieval_diagnostics
Revises: 0005_multimodal_processing
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_retrieval_diagnostics"
down_revision: str | None = "0005_multimodal_processing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

retrieval_event_decision = postgresql.ENUM(
    "ACCEPTED",
    "EMPTY",
    "LOW_CONFIDENCE",
    "BUDGET_EXHAUSTED",
    name="retrieval_event_decision",
    create_type=False,
)


def upgrade() -> None:
    """Create immutable, workspace-member-owned retrieval diagnostics."""

    retrieval_event_decision.create(op.get_bind(), checkfirst=False)
    op.create_table(
        "retrieval_events",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("selected_document_ids", sa.JSON(), nullable=False),
        sa.Column("selected_version_ids", sa.JSON(), nullable=False),
        sa.Column("modalities", sa.JSON(), nullable=False),
        sa.Column("decision", retrieval_event_decision, nullable=False),
        sa.Column("dense_model_version", sa.String(length=255), nullable=False),
        sa.Column("sparse_model_version", sa.String(length=255), nullable=False),
        sa.Column("reranker_model_version", sa.String(length=255), nullable=False),
        sa.Column("dense_candidate_count", sa.Integer(), nullable=False),
        sa.Column("sparse_candidate_count", sa.Integer(), nullable=False),
        sa.Column("fused_candidate_count", sa.Integer(), nullable=False),
        sa.Column("reranked_candidate_count", sa.Integer(), nullable=False),
        sa.Column("selected_candidate_count", sa.Integer(), nullable=False),
        sa.Column("consumed_tokens", sa.Integer(), nullable=False),
        sa.Column("token_budget", sa.Integer(), nullable=False),
        sa.Column("min_relevance_score", sa.Float(), nullable=False),
        sa.Column("diagnostics", sa.JSON(), nullable=False),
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
            "char_length(trim(query_text)) > 0",
            name="ck_retrieval_events_query_not_blank",
        ),
        sa.CheckConstraint(
            "dense_candidate_count >= 0",
            name="ck_retrieval_events_dense_count_nonnegative",
        ),
        sa.CheckConstraint(
            "sparse_candidate_count >= 0",
            name="ck_retrieval_events_sparse_count_nonnegative",
        ),
        sa.CheckConstraint(
            "fused_candidate_count >= 0",
            name="ck_retrieval_events_fused_count_nonnegative",
        ),
        sa.CheckConstraint(
            "reranked_candidate_count >= 0",
            name="ck_retrieval_events_reranked_count_nonnegative",
        ),
        sa.CheckConstraint(
            "selected_candidate_count >= 0",
            name="ck_retrieval_events_selected_count_nonnegative",
        ),
        sa.CheckConstraint(
            "consumed_tokens >= 0",
            name="ck_retrieval_events_consumed_tokens_nonnegative",
        ),
        sa.CheckConstraint(
            "token_budget > 0",
            name="ck_retrieval_events_token_budget_positive",
        ),
        sa.CheckConstraint(
            "min_relevance_score >= 0 AND min_relevance_score <= 1",
            name="ck_retrieval_events_min_relevance_range",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "requested_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            name="fk_retrieval_events_workspace_id_workspace_members",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_retrieval_events"),
        sa.UniqueConstraint(
            "workspace_id",
            "id",
            name="uq_retrieval_events_workspace_id",
        ),
    )
    op.create_index(
        "ix_retrieval_events_workspace_id_requested_by_created_at",
        "retrieval_events",
        ["workspace_id", "requested_by_user_id", "created_at"],
    )

    op.create_table(
        "retrieval_hits",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("retrieval_event_id", sa.Uuid(), nullable=False),
        sa.Column("point_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("document_page_id", sa.Uuid(), nullable=True),
        sa.Column("modality", sa.String(length=20), nullable=False),
        sa.Column("dense_rank", sa.Integer(), nullable=True),
        sa.Column("sparse_rank", sa.Integer(), nullable=True),
        sa.Column("fused_rank", sa.Integer(), nullable=False),
        sa.Column("rerank_rank", sa.Integer(), nullable=False),
        sa.Column("selected_rank", sa.Integer(), nullable=True),
        sa.Column("dense_score", sa.Float(), nullable=True),
        sa.Column("sparse_score", sa.Float(), nullable=True),
        sa.Column("rrf_score", sa.Float(), nullable=False),
        sa.Column("rerank_score", sa.Float(), nullable=False),
        sa.Column("selected", sa.Boolean(), nullable=False),
        sa.Column("payload_snapshot", sa.JSON(), nullable=False),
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
            "modality IN ('text', 'visual')",
            name="ck_retrieval_hits_modality_allowed",
        ),
        sa.CheckConstraint("fused_rank > 0", name="ck_retrieval_hits_fused_rank_positive"),
        sa.CheckConstraint(
            "rerank_rank > 0",
            name="ck_retrieval_hits_rerank_rank_positive",
        ),
        sa.CheckConstraint(
            "dense_rank IS NULL OR dense_rank > 0",
            name="ck_retrieval_hits_dense_rank_positive",
        ),
        sa.CheckConstraint(
            "sparse_rank IS NULL OR sparse_rank > 0",
            name="ck_retrieval_hits_sparse_rank_positive",
        ),
        sa.CheckConstraint(
            "selected_rank IS NULL OR selected_rank > 0",
            name="ck_retrieval_hits_selected_rank_positive",
        ),
        sa.CheckConstraint("rrf_score > 0", name="ck_retrieval_hits_rrf_score_positive"),
        sa.CheckConstraint(
            "rerank_score >= 0 AND rerank_score <= 1",
            name="ck_retrieval_hits_rerank_score_range",
        ),
        sa.CheckConstraint(
            "(selected AND selected_rank IS NOT NULL) OR (NOT selected AND selected_rank IS NULL)",
            name="ck_retrieval_hits_selection_consistent",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "retrieval_event_id"],
            ["retrieval_events.workspace_id", "retrieval_events.id"],
            name="fk_retrieval_hits_workspace_id_retrieval_events",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_retrieval_hits"),
        sa.UniqueConstraint(
            "retrieval_event_id",
            "point_id",
            name="uq_retrieval_hits_event_point",
        ),
        sa.UniqueConstraint(
            "retrieval_event_id",
            "rerank_rank",
            name="uq_retrieval_hits_event_rerank_rank",
        ),
    )
    op.create_index(
        "ix_retrieval_hits_workspace_id_event_rerank_rank",
        "retrieval_hits",
        ["workspace_id", "retrieval_event_id", "rerank_rank"],
    )


def downgrade() -> None:
    """Remove Phase 08 retrieval diagnostics without touching evidence."""

    op.drop_index(
        "ix_retrieval_hits_workspace_id_event_rerank_rank",
        table_name="retrieval_hits",
    )
    op.drop_table("retrieval_hits")
    op.drop_index(
        "ix_retrieval_events_workspace_id_requested_by_created_at",
        table_name="retrieval_events",
    )
    op.drop_table("retrieval_events")
    retrieval_event_decision.drop(op.get_bind(), checkfirst=False)
