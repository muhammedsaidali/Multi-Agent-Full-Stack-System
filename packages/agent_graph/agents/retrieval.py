"""Adapters from the measured Phase 08 retrieval service to research evidence."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from packages.agent_graph.contracts import EvidenceSource, ResearchEvidence
from packages.retrieval import EvidenceModality, HybridRetrievalResult, RetrievalScope


class RetrievalService(Protocol):
    """Measured retrieval subset required by one research adapter."""

    def retrieve(self, query: str, scope: RetrievalScope) -> HybridRetrievalResult: ...


class HybridRetrievalResearchAgent:
    """Run tenant-filtered text or visual retrieval for planned subqueries."""

    def __init__(self, service: RetrievalService, *, source: EvidenceSource) -> None:
        if source not in (EvidenceSource.DOCUMENT, EvidenceSource.VISUAL):
            raise ValueError("hybrid retrieval supports only document or visual research")
        self._service = service
        self._source = source

    def research(
        self,
        queries: tuple[str, ...],
        *,
        user_id: UUID,
        workspace_id: UUID,
        permitted_document_ids: tuple[UUID, ...],
    ) -> tuple[ResearchEvidence, ...]:
        modality = (
            EvidenceModality.TEXT
            if self._source is EvidenceSource.DOCUMENT
            else EvidenceModality.VISUAL
        )
        scope = RetrievalScope(
            user_id=user_id,
            workspace_id=workspace_id,
            selected_document_ids=permitted_document_ids,
            modalities=frozenset((modality,)),
        )
        evidence: dict[UUID, ResearchEvidence] = {}
        for query in queries:
            result = self._service.retrieve(query, scope)
            for candidate in result.selection.candidates:
                payload = candidate.payload
                item = ResearchEvidence(
                    evidence_id=payload.evidence_id,
                    source=self._source,
                    content=payload.content,
                    relevance=candidate.rerank_score,
                    workspace_id=payload.workspace_id,
                    document_id=payload.document_id,
                )
                existing = evidence.get(item.evidence_id)
                if existing is None or item.relevance > existing.relevance:
                    evidence[item.evidence_id] = item
        return tuple(
            sorted(evidence.values(), key=lambda item: (-item.relevance, str(item.evidence_id)))
        )
