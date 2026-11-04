"""Guard the page-level pilot metric against misleading cross-document scoring."""

import hashlib
import json
import statistics
from pathlib import Path
from types import SimpleNamespace

from scripts.benchmark_v2_retrieval import _score


def _point(document_id: str, page_number: int) -> SimpleNamespace:
    return SimpleNamespace(
        payload=SimpleNamespace(document_id=document_id, page_number=page_number)
    )


def test_cross_document_page_recall_requires_both_targets() -> None:
    expected = {("doc-a", 2), ("doc-b", 4)}

    assert _score([_point("doc-a", 2), _point("doc-a", 2)], expected) == {
        "recall_at_5": 0.5,
        "mrr_at_5": 1.0,
    }


def test_mrr_and_recall_are_bounded_to_top_five() -> None:
    expected = {("doc-a", 2)}
    points = [_point("noise", page) for page in range(1, 6)] + [_point("doc-a", 2)]

    assert _score(points, expected) == {"recall_at_5": 0.0, "mrr_at_5": 0.0}


def test_committed_raw_pilot_matches_frozen_cases_and_aggregates() -> None:
    root = Path(__file__).resolve().parents[2]
    dataset = root / "evaluations/datasets/benchmark-v2"
    report = json.loads(
        (root / "evaluations/reports/benchmark-v2-text-retrieval-raw-2026-11-04.json")
        .read_text(encoding="utf-8")
    )
    cases = dataset / "source_cases_pilot_5.jsonl"
    sources = dataset / "sources.json"
    assert report["cases_sha256"] == hashlib.sha256(cases.read_bytes()).hexdigest()
    assert report["sources_manifest_sha256"] == hashlib.sha256(sources.read_bytes()).hexdigest()
    samples = report["samples"]
    assert {sample["query_id"] for sample in samples} == {
        json.loads(line)["query_id"] for line in cases.read_text(encoding="utf-8").splitlines()
    }
    assert all(
        sample["indexed_target_pages"] == sample["labeled_target_pages"]
        for sample in samples
    )
    for aggregate in report["aggregates"]:
        method = aggregate["method"]
        assert aggregate["query_count"] == len(samples)
        assert aggregate["mean_recall_at_5"] == round(
            statistics.mean(sample[method]["recall_at_5"] for sample in samples), 4
        )
        assert aggregate["mean_mrr_at_5"] == round(
            statistics.mean(sample[method]["mrr_at_5"] for sample in samples), 4
        )


def test_expanded_retrieval_run_matches_thirteen_source_checked_cases() -> None:
    root = Path(__file__).resolve().parents[2]
    cases = root / "evaluations/datasets/benchmark-v2/source_cases.jsonl"
    artifact = json.loads(
        (root / "evaluations/reports/benchmark-v2-text-retrieval-13case-2026-11-04.json")
        .read_text(encoding="utf-8")
    )
    labels = [json.loads(line) for line in cases.read_text(encoding="utf-8").splitlines()]
    assert artifact["cases_sha256"] == hashlib.sha256(cases.read_bytes()).hexdigest()
    assert len(labels) == len(artifact["samples"]) == 13
    assert len({label["query_id"] for label in labels}) == len(labels)
    assert all(label["review_status"] == "source_checked_one_reviewer" for label in labels)
    assert all(
        sample["indexed_target_pages"] == sample["labeled_target_pages"]
        for sample in artifact["samples"]
    )
