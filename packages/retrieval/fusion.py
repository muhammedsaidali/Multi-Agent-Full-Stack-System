"""Deterministic Reciprocal Rank Fusion and parent-level deduplication."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from packages.retrieval.contracts import (
    FusedCandidate,
    RetrievalChannel,
    RetrievalPayload,
    RetrievedCandidate,
)


class FusionError(ValueError):
    """Candidate rankings cannot be fused without ambiguity."""


@dataclass
class _AccumulatedCandidate:
    payload: RetrievalPayload
    score: float = 0.0
    ranks: dict[RetrievalChannel, int] = field(default_factory=dict)
    scores: dict[RetrievalChannel, float] = field(default_factory=dict)


def reciprocal_rank_fusion(
    rankings: Mapping[RetrievalChannel, Sequence[RetrievedCandidate]],
    *,
    rank_constant: int = 60,
) -> tuple[FusedCandidate, ...]:
    """Fuse independent channel ranks with deterministic tie ordering."""

    if rank_constant <= 0:
        raise FusionError("RRF rank constant must be positive")
    accumulated: dict[UUID, _AccumulatedCandidate] = {}
    for channel, candidates in rankings.items():
        seen_in_channel: set[UUID] = set()
        for candidate in candidates:
            if candidate.channel is not channel:
                raise FusionError("candidate channel does not match its ranking")
            if candidate.point_id in seen_in_channel:
                raise FusionError("one channel cannot contain a duplicate point")
            seen_in_channel.add(candidate.point_id)
            current = accumulated.get(candidate.point_id)
            if current is None:
                current = _AccumulatedCandidate(payload=candidate.payload)
                accumulated[candidate.point_id] = current
            elif current.payload != candidate.payload:
                raise FusionError("the same point has inconsistent payloads across channels")
            current.score += 1.0 / (rank_constant + candidate.rank)
            current.ranks[channel] = candidate.rank
            current.scores[channel] = candidate.score
    fused = [
        FusedCandidate(
            point_id=point_id,
            payload=item.payload,
            rrf_score=item.score,
            channel_ranks=item.ranks,
            channel_scores=item.scores,
        )
        for point_id, item in accumulated.items()
    ]
    return tuple(sorted(fused, key=lambda item: (-item.rrf_score, str(item.point_id))))


def deduplicate_by_parent(
    candidates: Sequence[FusedCandidate],
) -> tuple[FusedCandidate, ...]:
    """Keep the strongest child per parent without changing fused rank order."""

    ordered = sorted(candidates, key=lambda item: (-item.rrf_score, str(item.point_id)))
    selected: list[FusedCandidate] = []
    seen_parents: set[UUID] = set()
    for candidate in ordered:
        parent_id = candidate.payload.parent_id
        if parent_id in seen_parents:
            continue
        seen_parents.add(parent_id)
        selected.append(candidate)
    return tuple(selected)
