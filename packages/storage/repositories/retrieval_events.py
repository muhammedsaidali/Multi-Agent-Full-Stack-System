"""Durable, tenant-filtered diagnostics for measured retrieval requests."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.config import RetrievalSettings
from packages.domain import (
    EntityNotFoundError,
    RetrievalEvent,
    RetrievalEventDecision,
    RetrievalHit,
)
from packages.retrieval import (
    HybridRetrievalResult,
    RetrievalChannel,
    RetrievalScope,
)
from packages.storage.repositories.workspaces import WorkspaceRepository


class RetrievalEventRepository:
    """Record and read retrieval traces through their requesting member."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def record(
        self,
        *,
        query: str,
        scope: RetrievalScope,
        result: HybridRetrievalResult,
        settings: RetrievalSettings,
        agent_run_id: UUID | None = None,
    ) -> RetrievalEvent:
        """Persist one event and its ordered reranked candidates transactionally."""

        WorkspaceRepository(self._session).get_for_user(
            workspace_id=scope.workspace_id,
            user_id=scope.user_id,
        )
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("retrieval query must not be blank")

        diagnostics = result.diagnostics
        selection = result.selection
        event = RetrievalEvent(
            workspace_id=scope.workspace_id,
            requested_by_user_id=scope.user_id,
            agent_run_id=agent_run_id,
            query_text=normalized_query,
            selected_document_ids=[str(item) for item in scope.selected_document_ids],
            selected_version_ids=[str(item) for item in scope.selected_version_ids],
            modalities=sorted(item.value for item in scope.modalities),
            decision=RetrievalEventDecision(selection.decision.value),
            dense_model_version=diagnostics.dense_model_version,
            sparse_model_version=diagnostics.sparse_model_version,
            reranker_model_version=diagnostics.reranker_model_version,
            dense_candidate_count=len(diagnostics.dense_point_ids),
            sparse_candidate_count=len(diagnostics.sparse_point_ids),
            fused_candidate_count=len(diagnostics.fused_point_ids),
            reranked_candidate_count=len(result.reranked_candidates),
            selected_candidate_count=len(selection.candidates),
            consumed_tokens=selection.consumed_tokens,
            token_budget=selection.token_budget,
            min_relevance_score=settings.retrieval_min_relevance_score,
            diagnostics={
                **diagnostics.model_dump(mode="json"),
                "low_confidence_point_ids": [
                    str(item) for item in selection.low_confidence_point_ids
                ],
                "budget_skipped_point_ids": [
                    str(item) for item in selection.budget_skipped_point_ids
                ],
            },
        )
        self._session.add(event)
        self._session.flush()

        fused_ranks = {
            point_id: rank
            for rank, point_id in enumerate(diagnostics.deduplicated_point_ids, start=1)
        }
        selected_ranks = {
            candidate.point_id: rank for rank, candidate in enumerate(selection.candidates, start=1)
        }
        for candidate in result.reranked_candidates:
            payload = candidate.payload
            snapshot = payload.to_qdrant_payload()
            snapshot.pop("content", None)
            snapshot["point_id"] = str(candidate.point_id)
            dense_rank = candidate.fused.channel_ranks.get(RetrievalChannel.DENSE)
            sparse_rank = candidate.fused.channel_ranks.get(RetrievalChannel.SPARSE)
            selected_rank = selected_ranks.get(candidate.point_id)
            self._session.add(
                RetrievalHit(
                    workspace_id=scope.workspace_id,
                    retrieval_event_id=event.id,
                    point_id=candidate.point_id,
                    evidence_id=payload.evidence_id,
                    parent_id=payload.parent_id,
                    document_id=payload.document_id,
                    document_version_id=payload.document_version_id,
                    document_page_id=payload.document_page_id,
                    modality=payload.modality.value,
                    dense_rank=dense_rank,
                    sparse_rank=sparse_rank,
                    fused_rank=fused_ranks[candidate.point_id],
                    rerank_rank=candidate.rank,
                    selected_rank=selected_rank,
                    dense_score=candidate.fused.channel_scores.get(RetrievalChannel.DENSE),
                    sparse_score=candidate.fused.channel_scores.get(RetrievalChannel.SPARSE),
                    rrf_score=candidate.fused.rrf_score,
                    rerank_score=candidate.rerank_score,
                    selected=selected_rank is not None,
                    payload_snapshot=snapshot,
                )
            )
        self._session.flush()
        return event

    def get(
        self,
        *,
        workspace_id: UUID,
        requested_by_user_id: UUID,
        retrieval_event_id: UUID,
    ) -> RetrievalEvent:
        """Return only an event owned by the requesting workspace member."""

        WorkspaceRepository(self._session).get_for_user(
            workspace_id=workspace_id,
            user_id=requested_by_user_id,
        )
        event = self._session.scalar(
            select(RetrievalEvent).where(
                RetrievalEvent.workspace_id == workspace_id,
                RetrievalEvent.requested_by_user_id == requested_by_user_id,
                RetrievalEvent.id == retrieval_event_id,
            )
        )
        if event is None:
            raise EntityNotFoundError("retrieval event")
        return event

    def list_hits(
        self,
        *,
        workspace_id: UUID,
        requested_by_user_id: UUID,
        retrieval_event_id: UUID,
    ) -> list[RetrievalHit]:
        """Return a scoped event's hits in deterministic reranker order."""

        self.get(
            workspace_id=workspace_id,
            requested_by_user_id=requested_by_user_id,
            retrieval_event_id=retrieval_event_id,
        )
        return list(
            self._session.scalars(
                select(RetrievalHit)
                .where(
                    RetrievalHit.workspace_id == workspace_id,
                    RetrievalHit.retrieval_event_id == retrieval_event_id,
                )
                .order_by(RetrievalHit.rerank_rank, RetrievalHit.point_id)
            )
        )

    def list_for_run(self, *, workspace_id: UUID, agent_run_id: UUID) -> list[RetrievalEvent]:
        """Return a run's retrieval attempts in deterministic execution order."""

        return list(
            self._session.scalars(
                select(RetrievalEvent)
                .where(
                    RetrievalEvent.workspace_id == workspace_id,
                    RetrievalEvent.agent_run_id == agent_run_id,
                )
                .order_by(RetrievalEvent.created_at, RetrievalEvent.id)
            )
        )

    def list_hits_for_event(
        self,
        *,
        workspace_id: UUID,
        retrieval_event_id: UUID,
    ) -> list[RetrievalHit]:
        """Return ordered hits after an owning run has already been authorized."""

        return list(
            self._session.scalars(
                select(RetrievalHit)
                .where(
                    RetrievalHit.workspace_id == workspace_id,
                    RetrievalHit.retrieval_event_id == retrieval_event_id,
                )
                .order_by(RetrievalHit.rerank_rank, RetrievalHit.point_id)
            )
        )
