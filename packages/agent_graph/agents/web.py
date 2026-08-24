"""Approved external-search adapter with deterministic URL checks downstream."""

from __future__ import annotations

from typing import Annotated, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from packages.agent_graph.contracts import EvidenceSource, ResearchEvidence

WebText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class WebSearchItem(BaseModel):
    """One externally fetched item before graph URL-policy validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: UUID
    url: WebText
    content: WebText
    relevance: Annotated[float, Field(ge=0, le=1)]


class ApprovedWebSearch(Protocol):
    """Search implementation enabled only by explicit server policy."""

    def search(self, query: str) -> tuple[WebSearchItem, ...]: ...


class ApprovedWebResearchAgent:
    """Collect approved search results; graph code still validates every URL."""

    def __init__(self, search: ApprovedWebSearch) -> None:
        self._search = search

    def research(self, queries: tuple[str, ...]) -> tuple[ResearchEvidence, ...]:
        evidence: dict[UUID, ResearchEvidence] = {}
        for query in queries:
            for item in self._search.search(query):
                converted = ResearchEvidence(
                    evidence_id=item.evidence_id,
                    source=EvidenceSource.WEB,
                    content=item.content,
                    relevance=item.relevance,
                    url=item.url,
                )
                existing = evidence.get(converted.evidence_id)
                if existing is None or converted.relevance > existing.relevance:
                    evidence[converted.evidence_id] = converted
        return tuple(
            sorted(evidence.values(), key=lambda item: (-item.relevance, str(item.evidence_id)))
        )
