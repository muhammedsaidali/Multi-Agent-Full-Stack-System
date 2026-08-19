"""Phase 08 quality gate over labelled data and ranked run output."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from evaluations.retrieval.metrics import RetrievalMetrics, compute_retrieval_metrics
from evaluations.retrieval.schema import (
    RetrievalEvaluationQuery,
    RetrievalRunEntry,
    load_retrieval_dataset,
    load_retrieval_run,
)


@dataclass(frozen=True, slots=True)
class RetrievalQualityThresholds:
    """Canonical Phase 08 quality and comparison gates."""

    hit_rate_at_5: float = 0.85
    recall_at_5: float = 0.75
    mean_reciprocal_rank: float = 0.70
    ndcg_at_5: float = 0.75
    minimum_baseline_delta: float = 0.01
    refusal_accuracy: float = 1.0


DEFAULT_THRESHOLDS = RetrievalQualityThresholds()


@dataclass(frozen=True, slots=True)
class RetrievalEvaluationReport:
    """All channel metrics plus actionable quality-gate failures."""

    metrics: dict[str, RetrievalMetrics]
    refusal_accuracy: float
    passed: bool
    failures: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        """Return a stable JSON report for CI artifacts and review."""

        return {
            "metrics": {name: metrics.to_dict() for name, metrics in self.metrics.items()},
            "refusal_accuracy": self.refusal_accuracy,
            "passed": self.passed,
            "failures": list(self.failures),
        }


def _rankings(
    entries: tuple[RetrievalRunEntry, ...],
    channel: str,
) -> dict[str, tuple[str, ...]]:
    return {entry.query_id: getattr(entry, channel) for entry in entries}


def _validate_alignment(
    queries: tuple[RetrievalEvaluationQuery, ...],
    entries: tuple[RetrievalRunEntry, ...],
) -> None:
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
        raise ValueError("retrieval run does not match dataset (" + "; ".join(details) + ")")


def evaluate_retrieval(
    queries: tuple[RetrievalEvaluationQuery, ...],
    entries: tuple[RetrievalRunEntry, ...],
    *,
    thresholds: RetrievalQualityThresholds = DEFAULT_THRESHOLDS,
) -> RetrievalEvaluationReport:
    """Evaluate thresholds, refusal behavior, reranking, and hybrid advantage."""

    _validate_alignment(queries, entries)
    channels = ("dense", "sparse", "fused", "hybrid")
    metrics = {
        channel: compute_retrieval_metrics(queries, _rankings(entries, channel))
        for channel in channels
    }
    expected_refusals = {query.query_id: query.should_refuse for query in queries}
    refusal_accuracy = sum(
        entry.refused is expected_refusals[entry.query_id] for entry in entries
    ) / len(entries)
    hybrid = metrics["hybrid"]
    failures: list[str] = []
    for name in (
        "hit_rate_at_5",
        "recall_at_5",
        "mean_reciprocal_rank",
        "ndcg_at_5",
    ):
        actual = getattr(hybrid, name)
        required = getattr(thresholds, name)
        if actual < required:
            failures.append(f"hybrid {name} {actual:.4f} is below {required:.4f}")
    if refusal_accuracy < thresholds.refusal_accuracy:
        failures.append(
            f"refusal_accuracy {refusal_accuracy:.4f} is below {thresholds.refusal_accuracy:.4f}"
        )

    comparison_metrics = (
        "hit_rate_at_5",
        "recall_at_5",
        "mean_reciprocal_rank",
        "ndcg_at_5",
    )
    for baseline in ("dense", "sparse"):
        average_delta = sum(
            getattr(hybrid, name) - getattr(metrics[baseline], name) for name in comparison_metrics
        ) / len(comparison_metrics)
        if average_delta < thresholds.minimum_baseline_delta:
            failures.append(
                f"hybrid average gain over {baseline} {average_delta:.4f} is below "
                f"{thresholds.minimum_baseline_delta:.4f}"
            )
    if hybrid.ndcg_at_5 < metrics["fused"].ndcg_at_5:
        failures.append("reranking reduces NDCG@5 relative to fused retrieval")

    return RetrievalEvaluationReport(
        metrics=metrics,
        refusal_accuracy=refusal_accuracy,
        passed=not failures,
        failures=tuple(failures),
    )


def evaluate_retrieval_files(
    dataset_path: Path,
    run_path: Path,
    *,
    thresholds: RetrievalQualityThresholds = DEFAULT_THRESHOLDS,
) -> RetrievalEvaluationReport:
    """Load JSONL contracts and run the complete retrieval quality gate."""

    return evaluate_retrieval(
        load_retrieval_dataset(dataset_path),
        load_retrieval_run(run_path),
        thresholds=thresholds,
    )
