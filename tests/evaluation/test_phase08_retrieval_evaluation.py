"""Phase 08 labelled retrieval metrics and regression-gate verification."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from evaluations.retrieval import (
    RetrievalEvaluationQuery,
    RetrievalRunEntry,
    compute_retrieval_metrics,
    evaluate_retrieval,
    evaluate_retrieval_files,
    load_retrieval_dataset,
    load_retrieval_run,
)
from evaluations.run_evaluation import main

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "evaluations" / "datasets" / "phase08_retrieval.jsonl"
REFERENCE_RUN = ROOT / "evaluations" / "retrieval" / "phase08_reference_run.jsonl"


@pytest.mark.evaluation
def test_labelled_dataset_covers_phase08_cases_and_modalities() -> None:
    queries = load_retrieval_dataset(DATASET)

    assert len(queries) == 13
    covered = {case for query in queries for case in query.test_case_ids}
    assert {f"TC-8.{number}" for number in range(1, 13)} <= covered
    assert {modality for query in queries for modality in query.expected_modalities} == {
        "text",
        "visual",
    }
    assert sum(query.should_refuse for query in queries) == 1


@pytest.mark.evaluation
def test_metric_definitions_match_known_ranking_math() -> None:
    queries = (
        RetrievalEvaluationQuery(
            query_id="q1",
            query="first",
            category="math",
            test_case_ids=("TC-8.9",),
            relevance={"a": 3, "b": 1},
        ),
        RetrievalEvaluationQuery(
            query_id="q2",
            query="second",
            category="math",
            test_case_ids=("TC-8.9",),
            relevance={"c": 3},
        ),
    )

    metrics = compute_retrieval_metrics(
        queries,
        {
            "q1": ("a", "noise", "b"),
            "q2": ("noise", "c"),
        },
    )

    assert metrics.query_count == 2
    assert metrics.precision_at_5 == pytest.approx(0.3)
    assert metrics.recall_at_5 == 1.0
    assert metrics.hit_rate_at_5 == 1.0
    assert metrics.mean_reciprocal_rank == pytest.approx(0.75)
    assert metrics.mean_average_precision == pytest.approx((5 / 6 + 1 / 2) / 2)
    assert 0 < metrics.ndcg_at_5 < 1


@pytest.mark.evaluation
def test_reference_run_passes_quality_and_hybrid_advantage_gates() -> None:
    report = evaluate_retrieval_files(DATASET, REFERENCE_RUN)

    assert report.passed is True
    assert report.failures == ()
    assert report.refusal_accuracy == 1.0
    hybrid = report.metrics["hybrid"]
    assert hybrid.hit_rate_at_5 == 1.0
    assert hybrid.recall_at_5 == 1.0
    assert hybrid.mean_reciprocal_rank == 1.0
    assert hybrid.mean_average_precision == 1.0
    assert hybrid.ndcg_at_5 == 1.0
    assert hybrid.mean_reciprocal_rank > report.metrics["dense"].mean_reciprocal_rank
    assert hybrid.mean_reciprocal_rank > report.metrics["sparse"].mean_reciprocal_rank
    assert hybrid.ndcg_at_5 > report.metrics["fused"].ndcg_at_5


@pytest.mark.evaluation
def test_gate_fails_a_hybrid_and_refusal_regression() -> None:
    queries = load_retrieval_dataset(DATASET)
    regressed = tuple(
        entry.model_copy(
            update={
                "hybrid": entry.dense,
                "refused": False,
            }
        )
        for entry in load_retrieval_run(REFERENCE_RUN)
    )

    report = evaluate_retrieval(queries, regressed)

    assert report.passed is False
    assert any("hybrid hit_rate_at_5" in failure for failure in report.failures)
    assert any("gain over dense" in failure for failure in report.failures)
    assert any("refusal_accuracy" in failure for failure in report.failures)


@pytest.mark.evaluation
def test_run_rejects_duplicate_evidence_and_dataset_drift() -> None:
    with pytest.raises(ValidationError, match="duplicate evidence"):
        RetrievalRunEntry(
            query_id="q1",
            dense=("same", "same"),
            sparse=(),
            fused=(),
            hybrid=(),
        )

    queries = load_retrieval_dataset(DATASET)
    entries = load_retrieval_run(REFERENCE_RUN)[:-1]
    with pytest.raises(ValueError, match="missing queries: q13"):
        evaluate_retrieval(queries, entries)


@pytest.mark.evaluation
def test_cli_returns_success_and_prints_machine_readable_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["retrieval", "--dataset", str(DATASET), "--run", str(REFERENCE_RUN)])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert '"passed": true' in output
    assert '"hit_rate_at_5": 1.0' in output
