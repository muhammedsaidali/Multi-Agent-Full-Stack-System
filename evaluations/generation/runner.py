"""Phase 09 quality gate over labelled grounded-generation output."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from evaluations.generation.metrics import GenerationMetrics, compute_generation_metrics
from evaluations.generation.schema import (
    GenerationEvaluationQuery,
    GenerationRunEntry,
    load_generation_dataset,
    load_generation_run,
)


@dataclass(frozen=True, slots=True)
class GenerationQualityThresholds:
    """Canonical Phase 09 acceptance targets."""

    citation_correctness: float = 0.95
    citation_completeness: float = 0.90
    maximum_unsupported_claim_rate: float = 0.05
    correct_refusal_rate: float = 0.90
    decision_accuracy: float = 1.0


DEFAULT_THRESHOLDS = GenerationQualityThresholds()


@dataclass(frozen=True, slots=True)
class GenerationEvaluationReport:
    """All generation metrics and actionable gate failures."""

    metrics: GenerationMetrics
    passed: bool
    failures: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        """Return a stable JSON report for CI and review evidence."""

        return {
            "metrics": self.metrics.to_dict(),
            "passed": self.passed,
            "failures": list(self.failures),
        }


def evaluate_generation(
    queries: tuple[GenerationEvaluationQuery, ...],
    entries: tuple[GenerationRunEntry, ...],
    *,
    thresholds: GenerationQualityThresholds = DEFAULT_THRESHOLDS,
) -> GenerationEvaluationReport:
    """Align one run with its labels and enforce every Phase 09 threshold."""

    query_ids = {query.query_id for query in queries}
    run_ids = {entry.query_id for entry in entries}
    missing = sorted(query_ids - run_ids)
    unknown = sorted(run_ids - query_ids)
    if missing or unknown:
        details = []
        if missing:
            details.append(f"missing queries: {', '.join(missing)}")
        if unknown:
            details.append(f"unknown queries: {', '.join(unknown)}")
        raise ValueError("generation run does not match dataset (" + "; ".join(details) + ")")
    metrics = compute_generation_metrics(queries, entries)
    failures: list[str] = []
    for name in ("citation_correctness", "citation_completeness", "correct_refusal_rate"):
        actual = getattr(metrics, name)
        required = getattr(thresholds, name)
        if actual < required:
            failures.append(f"{name} {actual:.4f} is below {required:.4f}")
    if metrics.unsupported_claim_rate > thresholds.maximum_unsupported_claim_rate:
        failures.append(
            "unsupported_claim_rate "
            f"{metrics.unsupported_claim_rate:.4f} exceeds "
            f"{thresholds.maximum_unsupported_claim_rate:.4f}"
        )
    if metrics.decision_accuracy < thresholds.decision_accuracy:
        failures.append(
            f"decision_accuracy {metrics.decision_accuracy:.4f} is below "
            f"{thresholds.decision_accuracy:.4f}"
        )
    return GenerationEvaluationReport(
        metrics=metrics,
        passed=not failures,
        failures=tuple(failures),
    )


def evaluate_generation_files(
    dataset_path: Path,
    run_path: Path,
    *,
    thresholds: GenerationQualityThresholds = DEFAULT_THRESHOLDS,
) -> GenerationEvaluationReport:
    """Load JSONL contracts and run the complete generation quality gate."""

    return evaluate_generation(
        load_generation_dataset(dataset_path),
        load_generation_run(run_path),
        thresholds=thresholds,
    )
