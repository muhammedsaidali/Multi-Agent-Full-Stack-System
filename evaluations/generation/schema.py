"""Strict JSONL contracts for labelled grounded-generation evaluations."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class GenerationRunDecision(StrEnum):
    """Observable outcome recorded by a grounded-generation run."""

    ANSWERED = "answered"
    PARTIAL = "partial"
    REFUSED = "refused"
    FAILED_SAFE = "failed_safe"


class CitationLabel(BaseModel):
    """One exact evidence, document, and page tuple accepted for a claim."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: Identifier
    document_id: Identifier
    page_number: Annotated[int | None, Field(ge=1)] = None


class GenerationEvaluationQuery(BaseModel):
    """One human-labelled generation request and its supported claims."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: Identifier
    query: Identifier
    category: Identifier
    test_case_ids: tuple[Identifier, ...]
    expected_decision: GenerationRunDecision
    expected_claims: dict[Identifier, tuple[CitationLabel, ...]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_coherent_expectations(self) -> Self:
        """Keep refusal/failure labels separate from answerable claim labels."""

        if len(set(self.test_case_ids)) != len(self.test_case_ids):
            raise ValueError("test case identifiers must be unique")
        expects_answer = self.expected_decision in {
            GenerationRunDecision.ANSWERED,
            GenerationRunDecision.PARTIAL,
        }
        if expects_answer != bool(self.expected_claims):
            raise ValueError("answerable queries require claims; refusal/failure queries do not")
        if any(not citations for citations in self.expected_claims.values()):
            raise ValueError("every expected claim requires an accepted citation")
        return self


class GenerationRunClaim(BaseModel):
    """One claim and the exact locators emitted by a generation run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: Identifier
    citations: tuple[CitationLabel, ...]

    @model_validator(mode="after")
    def require_unique_citations(self) -> Self:
        """Prevent duplicated locators from inflating citation scores."""

        if not self.citations:
            raise ValueError("a predicted claim requires citations")
        if len(set(self.citations)) != len(self.citations):
            raise ValueError("predicted claim citations must be unique")
        return self


class GenerationRunEntry(BaseModel):
    """One reproducible grounded-generation outcome."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: Identifier
    decision: GenerationRunDecision
    claims: tuple[GenerationRunClaim, ...] = ()

    @model_validator(mode="after")
    def require_decision_shape(self) -> Self:
        """Only answered or partial outcomes may contain factual claims."""

        has_answer = self.decision in {
            GenerationRunDecision.ANSWERED,
            GenerationRunDecision.PARTIAL,
        }
        if has_answer != bool(self.claims):
            raise ValueError(
                "answer decisions require claims; refusal/failure decisions forbid them"
            )
        claim_ids = [claim.claim_id for claim in self.claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("generation run claim identifiers must be unique")
        return self


def _load_jsonl(path: Path) -> list[dict[str, object]]:
    if not path.is_file():
        raise FileNotFoundError(path)
    records: list[dict[str, object]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSONL at {path}:{line_number}") from error
        if not isinstance(value, dict):
            raise ValueError(f"JSONL record at {path}:{line_number} must be an object")
        records.append(value)
    if not records:
        raise ValueError(f"evaluation file is empty: {path}")
    return records


def load_generation_dataset(path: Path) -> tuple[GenerationEvaluationQuery, ...]:
    """Load labelled queries and reject repeated identities."""

    queries = tuple(GenerationEvaluationQuery.model_validate(item) for item in _load_jsonl(path))
    identifiers = [item.query_id for item in queries]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("generation dataset contains duplicate query identifiers")
    return queries


def load_generation_run(path: Path) -> tuple[GenerationRunEntry, ...]:
    """Load generation outputs and reject repeated query identities."""

    entries = tuple(GenerationRunEntry.model_validate(item) for item in _load_jsonl(path))
    identifiers = [item.query_id for item in entries]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("generation run contains duplicate query identifiers")
    return entries
