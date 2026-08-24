"""Strict JSONL contracts for labelled queries and retrieval runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
RelevanceGrade = Annotated[int, Field(ge=1, le=3)]


class RetrievalEvaluationQuery(BaseModel):
    """One human-labelled query with graded evidence and expected refusal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: Identifier
    query: Identifier
    category: Identifier
    test_case_ids: tuple[Identifier, ...]
    relevance: dict[Identifier, RelevanceGrade]
    expected_modalities: tuple[Identifier, ...] = ()
    should_refuse: bool = False

    @model_validator(mode="after")
    def require_coherent_labels(self) -> Self:
        """Keep positive labels and refusal labels mutually exclusive."""

        if len(set(self.test_case_ids)) != len(self.test_case_ids):
            raise ValueError("test case identifiers must be unique")
        if self.should_refuse == bool(self.relevance):
            raise ValueError(
                "refusal queries require no relevant evidence; positive queries require labels"
            )
        if any(item not in {"text", "visual"} for item in self.expected_modalities):
            raise ValueError("expected modalities must be text or visual")
        return self


class RetrievalRunEntry(BaseModel):
    """Ranked outputs for single-channel, fused, and reranked retrieval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: Identifier
    dense: tuple[Identifier, ...]
    sparse: tuple[Identifier, ...]
    fused: tuple[Identifier, ...]
    hybrid: tuple[Identifier, ...]
    refused: bool = False

    @model_validator(mode="after")
    def require_unique_rankings(self) -> Self:
        """Reject duplicate evidence because ranks must be unambiguous."""

        for name in ("dense", "sparse", "fused", "hybrid"):
            ranking = getattr(self, name)
            if len(set(ranking)) != len(ranking):
                raise ValueError(f"{name} ranking contains duplicate evidence")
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


def load_retrieval_dataset(path: Path) -> tuple[RetrievalEvaluationQuery, ...]:
    """Load a non-empty dataset and reject repeated query identifiers."""

    queries = tuple(RetrievalEvaluationQuery.model_validate(item) for item in _load_jsonl(path))
    identifiers = [item.query_id for item in queries]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("retrieval dataset contains duplicate query identifiers")
    return queries


def load_retrieval_run(path: Path) -> tuple[RetrievalRunEntry, ...]:
    """Load ranked outputs and reject repeated query identifiers."""

    entries = tuple(RetrievalRunEntry.model_validate(item) for item in _load_jsonl(path))
    identifiers = [item.query_id for item in entries]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("retrieval run contains duplicate query identifiers")
    return entries
