"""Versioned, reproducible composite evaluation manifests and regression gates."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from evaluations.generation import evaluate_generation_files
from evaluations.retrieval import evaluate_retrieval_files

Version = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class EvaluationInputs(BaseModel):
    """Repository-relative labelled datasets and immutable run outputs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    retrieval_dataset: Version
    retrieval_run: Version
    generation_dataset: Version
    generation_run: Version


class RegressionBaselines(BaseModel):
    """Approved metric baselines and maximum tolerated degradation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    retrieval_ndcg_at_5: Annotated[float, Field(ge=0, le=1)]
    retrieval_recall_at_5: Annotated[float, Field(ge=0, le=1)]
    citation_correctness: Annotated[float, Field(ge=0, le=1)]
    maximum_unsupported_claim_rate: Annotated[float, Field(ge=0, le=1)]
    maximum_quality_degradation: Annotated[float, Field(ge=0, le=1)] = 0.02


class ExperimentManifest(BaseModel):
    """All versions and configuration required to reproduce one evaluation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Annotated[int, Field(ge=1)]
    experiment_id: Version
    dataset_version: Version
    prompt_version: Version
    agent_graph_version: Version
    model_versions: dict[Version, Version]
    retrieval_config: dict[Version, int | float | str | bool]
    inputs: EvaluationInputs
    baselines: RegressionBaselines


def load_experiment_manifest(path: Path) -> ExperimentManifest:
    """Load one strict manifest without accepting undeclared configuration."""

    return ExperimentManifest.model_validate_json(path.read_text(encoding="utf-8"))


def evaluate_experiment(manifest_path: Path, *, root: Path) -> dict[str, object]:
    """Run both quality gates and return a deterministic, fingerprinted report."""

    manifest = load_experiment_manifest(manifest_path)
    input_paths = {
        "retrieval_dataset": _resolve_input(root, manifest.inputs.retrieval_dataset),
        "retrieval_run": _resolve_input(root, manifest.inputs.retrieval_run),
        "generation_dataset": _resolve_input(root, manifest.inputs.generation_dataset),
        "generation_run": _resolve_input(root, manifest.inputs.generation_run),
    }
    retrieval = evaluate_retrieval_files(
        input_paths["retrieval_dataset"], input_paths["retrieval_run"]
    )
    generation = evaluate_generation_files(
        input_paths["generation_dataset"], input_paths["generation_run"]
    )
    failures = [*retrieval.failures, *generation.failures]
    hybrid = retrieval.metrics["hybrid"]
    allowed = manifest.baselines.maximum_quality_degradation
    _require_no_degradation(
        failures,
        "retrieval_ndcg_at_5",
        hybrid.ndcg_at_5,
        manifest.baselines.retrieval_ndcg_at_5,
        allowed,
    )
    _require_no_degradation(
        failures,
        "retrieval_recall_at_5",
        hybrid.recall_at_5,
        manifest.baselines.retrieval_recall_at_5,
        allowed,
    )
    _require_no_degradation(
        failures,
        "citation_correctness",
        generation.metrics.citation_correctness,
        manifest.baselines.citation_correctness,
        allowed,
    )
    unsupported_limit = manifest.baselines.maximum_unsupported_claim_rate + allowed
    if generation.metrics.unsupported_claim_rate > unsupported_limit:
        failures.append(
            "unsupported_claim_rate "
            f"{generation.metrics.unsupported_claim_rate:.4f} exceeds regression limit "
            f"{unsupported_limit:.4f}"
        )

    manifest_data = manifest.model_dump(mode="json")
    hashes = {name: _sha256(path) for name, path in sorted(input_paths.items())}
    fingerprint = hashlib.sha256(
        json.dumps(
            {"manifest": manifest_data, "input_sha256": hashes},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": 1,
        "experiment_id": manifest.experiment_id,
        "fingerprint": fingerprint,
        "versions": {
            "dataset": manifest.dataset_version,
            "prompt": manifest.prompt_version,
            "agent_graph": manifest.agent_graph_version,
            "models": manifest.model_versions,
        },
        "retrieval_config": manifest.retrieval_config,
        "input_sha256": hashes,
        "retrieval": retrieval.to_dict(),
        "generation": generation.to_dict(),
        "passed": not failures,
        "failures": failures,
    }


def write_experiment_report(report: dict[str, object], output_path: Path) -> None:
    """Write a stable report suitable for CI artifacts and review."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _resolve_input(root: Path, relative_path: str) -> Path:
    root = root.resolve()
    candidate = (root / relative_path).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError(f"evaluation input escapes repository root: {relative_path}")
    if not candidate.is_file():
        raise FileNotFoundError(candidate)
    return candidate


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _require_no_degradation(
    failures: list[str],
    name: str,
    actual: float,
    baseline: float,
    allowed: float,
) -> None:
    minimum = max(0.0, baseline - allowed)
    if actual < minimum:
        failures.append(
            f"{name} {actual:.4f} is below regression limit {minimum:.4f} (baseline {baseline:.4f})"
        )
