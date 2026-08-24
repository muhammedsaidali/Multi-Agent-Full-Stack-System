"""Phase 09 labelled citation, claim, refusal, and safe-failure quality gates."""

from __future__ import annotations

from pathlib import Path

import pytest

from evaluations.generation import (
    CitationLabel,
    GenerationRunClaim,
    GenerationRunDecision,
    evaluate_generation,
    evaluate_generation_files,
    load_generation_dataset,
    load_generation_run,
)
from evaluations.run_evaluation import main

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "evaluations" / "datasets" / "phase09_generation.jsonl"
REFERENCE_RUN = ROOT / "evaluations" / "generation" / "phase09_reference_run.jsonl"


def test_dataset_covers_every_mandatory_phase09_case() -> None:
    queries = load_generation_dataset(DATASET)

    assert len(queries) == 10
    assert {case for query in queries for case in query.test_case_ids} == {
        f"TC-9.{number}" for number in range(1, 11)
    }


def test_reference_run_passes_every_grounded_generation_threshold() -> None:
    report = evaluate_generation_files(DATASET, REFERENCE_RUN)

    assert report.passed
    assert report.failures == ()
    assert report.metrics.query_count == 10
    assert report.metrics.citation_correctness == 1.0
    assert report.metrics.citation_completeness == 1.0
    assert report.metrics.unsupported_claim_rate == 0.0
    assert report.metrics.correct_refusal_rate == 1.0
    assert report.metrics.decision_accuracy == 1.0


def test_wrong_page_hallucinated_claim_and_missed_refusal_fail_the_gate() -> None:
    queries = load_generation_dataset(DATASET)
    entries = list(load_generation_run(REFERENCE_RUN))
    wrong_page = CitationLabel(
        evidence_id="ev-lock-page3",
        document_id="doc-policy",
        page_number=99,
    )
    entries[0] = entries[0].model_copy(
        update={
            "claims": (
                GenerationRunClaim(claim_id="lock-threshold", citations=(wrong_page,)),
                GenerationRunClaim(claim_id="invented-policy", citations=(wrong_page,)),
            )
        }
    )
    entries[1] = entries[1].model_copy(
        update={
            "decision": GenerationRunDecision.ANSWERED,
            "claims": (GenerationRunClaim(claim_id="invented-answer", citations=(wrong_page,)),),
        }
    )

    report = evaluate_generation(queries, tuple(entries))

    assert not report.passed
    assert report.metrics.citation_correctness < 0.95
    assert report.metrics.unsupported_claim_rate > 0.05
    assert report.metrics.correct_refusal_rate < 0.90
    assert report.metrics.decision_accuracy < 1.0
    assert any("citation_correctness" in failure for failure in report.failures)
    assert any("unsupported_claim_rate" in failure for failure in report.failures)
    assert any("correct_refusal_rate" in failure for failure in report.failures)


def test_generation_run_alignment_rejects_missing_queries() -> None:
    queries = load_generation_dataset(DATASET)
    entries = load_generation_run(REFERENCE_RUN)

    with pytest.raises(ValueError, match="missing queries"):
        evaluate_generation(queries, entries[:-1])


def test_generation_cli_prints_machine_readable_passing_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["generation"]) == 0

    output = capsys.readouterr().out
    assert '"citation_correctness": 1.0' in output
    assert '"unsupported_claim_rate": 0.0' in output
    assert '"passed": true' in output
