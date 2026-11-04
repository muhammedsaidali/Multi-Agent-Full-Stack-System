"""Do not turn a provider-rate-limit response into an answer-quality score."""

import hashlib
import json
from pathlib import Path


def test_single_case_answer_pilot_records_provider_failure() -> None:
    root = Path(__file__).resolve().parents[2]
    cases = root / "evaluations/datasets/benchmark-v2/source_cases_pilot_5.jsonl"
    artifact = json.loads(
        (root / "evaluations/reports/benchmark-v2-answer-pilot-2026-11-04.json")
        .read_text(encoding="utf-8")
    )
    assert artifact["cases_sha256"] == hashlib.sha256(cases.read_bytes()).hexdigest()
    assert artifact["query_id"] == "b2-001"
    assert artifact["expected_answer"] == "2023"
    assert artifact["provider"] == "groq"
    assert artifact["actual_outcome"] == "insufficient_evidence"
    assert "rate-limited" in artifact["actual_answer"]
    assert artifact["claim_count"] == 0
    assert artifact["evidence_count"] == 0
    assert artifact["failed_agents"] == ["document_research"]


def test_local_diagnostic_shows_truthful_research_failure_after_fix() -> None:
    root = Path(__file__).resolve().parents[2] / "evaluations/reports"
    before = json.loads(
        (root / "benchmark-v2-answer-pilot-ollama-diagnostic-2026-11-04.json")
        .read_text(encoding="utf-8")
    )
    after = json.loads(
        (root / "benchmark-v2-answer-pilot-ollama-recheck-2026-11-04.json")
        .read_text(encoding="utf-8")
    )
    assert before["query_id"] == after["query_id"] == "b2-001"
    assert before["configuration"] == after["configuration"]
    assert before["failed_agents"] == after["failed_agents"] == [
        "document_research",
        "document_research",
    ]
    assert "do not contain enough evidence" in before["actual_answer"]
    assert after["actual_answer"] == (
        "The selected sources could not be searched successfully. Please retry later."
    )
    assert after["evidence_count"] == after["claim_count"] == 0
