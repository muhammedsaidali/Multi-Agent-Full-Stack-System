"""Tests for durable, workspace-scoped retrieval diagnostics."""

from __future__ import annotations

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID

import pytest
from sqlalchemy import Engine, create_engine, event

from packages.config import RetrievalSettings
from packages.domain import (
    Base,
    EntityNotFoundError,
    RetrievalEventDecision,
    WorkspaceAccessError,
)
from packages.retrieval import (
    ContextSelection,
    EvidenceModality,
    FusedCandidate,
    HybridRetrievalDiagnostics,
    HybridRetrievalResult,
    RerankedCandidate,
    RetrievalChannel,
    RetrievalDecision,
    RetrievalPayload,
    RetrievalScope,
)
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import (
    RetrievalEventRepository,
    UserRepository,
    WorkspaceRepository,
)


@pytest.fixture
def database_engine() -> Iterator[Engine]:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _payload(
    ordinal: int,
    *,
    user_id: UUID,
    workspace_id: UUID,
) -> RetrievalPayload:
    point_id = UUID(f"70000000-0000-0000-0000-{ordinal:012d}")
    return RetrievalPayload(
        point_id=point_id,
        authorized_user_ids=(user_id,),
        workspace_id=workspace_id,
        document_id=UUID("30000000-0000-0000-0000-000000000003"),
        document_version_id=UUID("40000000-0000-0000-0000-000000000004"),
        document_page_id=UUID("50000000-0000-0000-0000-000000000005"),
        page_number=1,
        evidence_id=point_id,
        parent_id=UUID(f"60000000-0000-0000-0000-{ordinal:012d}"),
        child_chunk_id=point_id,
        modality=EvidenceModality.TEXT,
        stable_id=f"evidence-{ordinal}",
        content=f"Sensitive evidence text {ordinal}",
        token_count=3,
        embedding_model_version="embedding-v1",
    )


def _result(*, user_id: UUID, workspace_id: UUID) -> HybridRetrievalResult:
    first_payload = _payload(1, user_id=user_id, workspace_id=workspace_id)
    second_payload = _payload(2, user_id=user_id, workspace_id=workspace_id)
    first_fused = FusedCandidate(
        point_id=first_payload.point_id,
        payload=first_payload,
        rrf_score=0.04,
        channel_ranks={RetrievalChannel.DENSE: 2, RetrievalChannel.SPARSE: 1},
        channel_scores={RetrievalChannel.DENSE: 0.8, RetrievalChannel.SPARSE: 0.9},
    )
    second_fused = FusedCandidate(
        point_id=second_payload.point_id,
        payload=second_payload,
        rrf_score=0.02,
        channel_ranks={RetrievalChannel.DENSE: 1},
        channel_scores={RetrievalChannel.DENSE: 0.95},
    )
    first = RerankedCandidate(
        fused=first_fused,
        rerank_score=0.9,
        reranker_model_version="reranker-v1",
        rank=1,
    )
    second = RerankedCandidate(
        fused=second_fused,
        rerank_score=0.8,
        reranker_model_version="reranker-v1",
        rank=2,
    )
    selection = ContextSelection(
        decision=RetrievalDecision.ACCEPTED,
        candidates=(first,),
        token_budget=3,
        consumed_tokens=3,
        budget_skipped_point_ids=(second.point_id,),
    )
    diagnostics = HybridRetrievalDiagnostics(
        dense_model_version="dense-v1",
        sparse_model_version="sparse-v1",
        reranker_model_version="reranker-v1",
        dense_point_ids=(second.point_id, first.point_id),
        sparse_point_ids=(first.point_id,),
        fused_point_ids=(first.point_id, second.point_id),
        deduplicated_point_ids=(first.point_id, second.point_id),
        reranked_point_ids=(first.point_id, second.point_id),
        selected_point_ids=(first.point_id,),
        modality_candidate_counts={
            EvidenceModality.TEXT: 2,
            EvidenceModality.VISUAL: 0,
        },
        decision=RetrievalDecision.ACCEPTED,
        consumed_tokens=3,
    )
    return HybridRetrievalResult(
        selection=selection,
        diagnostics=diagnostics,
        reranked_candidates=(first, second),
    )


def test_records_event_and_ordered_hits_without_evidence_text(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        owner = UserRepository(session).create(email="owner@example.com", display_name="Owner")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=owner.id,
            name="Research",
        )
        scope = RetrievalScope(
            user_id=owner.id,
            workspace_id=workspace.id,
            selected_document_ids=(UUID("30000000-0000-0000-0000-000000000003"),),
            modalities=frozenset({EvidenceModality.TEXT}),
        )
        recorded = RetrievalEventRepository(session).record(
            query="  account threshold  ",
            scope=scope,
            result=_result(user_id=owner.id, workspace_id=workspace.id),
            settings=RetrievalSettings(retrieval_min_relevance_score=0.4),
        )
        event_id = recorded.id
        owner_id = owner.id
        workspace_id = workspace.id

    with session_scope(factory) as session:
        repository = RetrievalEventRepository(session)
        recorded = repository.get(
            workspace_id=workspace_id,
            requested_by_user_id=owner_id,
            retrieval_event_id=event_id,
        )
        hits = repository.list_hits(
            workspace_id=workspace_id,
            requested_by_user_id=owner_id,
            retrieval_event_id=event_id,
        )

        assert recorded.query_text == "account threshold"
        assert recorded.decision is RetrievalEventDecision.ACCEPTED
        assert recorded.reranked_candidate_count == 2
        assert recorded.selected_candidate_count == 1
        assert recorded.selected_document_ids == ["30000000-0000-0000-0000-000000000003"]
        assert recorded.modalities == ["text"]
        assert recorded.min_relevance_score == 0.4
        assert len(hits) == 2
        assert [hit.rerank_rank for hit in hits] == [1, 2]
        assert hits[0].selected is True
        assert hits[0].selected_rank == 1
        assert hits[0].dense_rank == 2
        assert hits[0].sparse_rank == 1
        assert hits[1].selected is False
        assert hits[1].selected_rank is None
        assert "content" not in hits[0].payload_snapshot
        assert recorded.diagnostics["budget_skipped_point_ids"] == [str(hits[1].point_id)]


def test_event_reads_require_same_requesting_member(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        owner = UserRepository(session).create(email="owner@example.com", display_name="Owner")
        member = UserRepository(session).create(email="member@example.com", display_name="Member")
        outsider = UserRepository(session).create(
            email="outsider@example.com",
            display_name="Outsider",
        )
        workspace_repository = WorkspaceRepository(session)
        workspace = workspace_repository.create_with_owner(
            owner_user_id=owner.id,
            name="Research",
        )
        workspace_repository.add_member(workspace_id=workspace.id, user_id=member.id)
        scope = RetrievalScope(user_id=owner.id, workspace_id=workspace.id)
        recorded = RetrievalEventRepository(session).record(
            query="account threshold",
            scope=scope,
            result=_result(user_id=owner.id, workspace_id=workspace.id),
            settings=RetrievalSettings(),
        )
        event_id = recorded.id
        workspace_id = workspace.id
        member_id = member.id
        outsider_id = outsider.id

    with session_scope(factory) as session:
        repository = RetrievalEventRepository(session)
        with pytest.raises(EntityNotFoundError, match="retrieval event"):
            repository.get(
                workspace_id=workspace_id,
                requested_by_user_id=member_id,
                retrieval_event_id=event_id,
            )
        with pytest.raises(WorkspaceAccessError):
            repository.get(
                workspace_id=workspace_id,
                requested_by_user_id=outsider_id,
                retrieval_event_id=event_id,
            )
