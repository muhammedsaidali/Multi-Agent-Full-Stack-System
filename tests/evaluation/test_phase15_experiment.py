"""TC-15.5 and TC-15.6 reproducibility and regression-gate verification."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from evaluations.experiment import (
    evaluate_experiment,
    load_experiment_manifest,
)
from evaluations.run_evaluation import main

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "evaluations" / "manifests" / "phase15_reference.json"


@pytest.mark.evaluation
def test_reference_manifest_records_every_reproducibility_version() -> None:
    manifest = load_experiment_manifest(MANIFEST)

    assert manifest.schema_version == 1
    assert manifest.dataset_version
    assert manifest.prompt_version
    assert manifest.agent_graph_version
    assert set(manifest.model_versions) == {"embedding", "reranker", "text", "vision"}
    assert manifest.retrieval_config


@pytest.mark.evaluation
def test_reference_experiment_is_deterministic_and_passes() -> None:
    first = evaluate_experiment(MANIFEST, root=ROOT)
    second = evaluate_experiment(MANIFEST, root=ROOT)

    assert first == second
    assert first["passed"] is True
    assert first["failures"] == []
    assert len(str(first["fingerprint"])) == 64


@pytest.mark.evaluation
def test_regression_baseline_rejects_degraded_approved_metric(tmp_path: Path) -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    data["baselines"]["retrieval_ndcg_at_5"] = 1.0
    data["baselines"]["maximum_quality_degradation"] = 0.0
    for input_path in data["inputs"].values():
        source = ROOT / input_path
        destination = tmp_path / input_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    regressed_run = tmp_path / data["inputs"]["retrieval_run"]
    original = regressed_run.read_text(encoding="utf-8")
    records = [json.loads(line) for line in original.splitlines() if line.strip()]
    records[0]["hybrid"] = list(reversed(records[0]["hybrid"]))
    regressed_run.write_text(
        "".join(json.dumps(record) + "\n" for record in records), encoding="utf-8"
    )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    report = evaluate_experiment(manifest, root=tmp_path)

    assert report["passed"] is False
    assert any("retrieval_ndcg_at_5" in failure for failure in report["failures"])


@pytest.mark.evaluation
def test_cli_writes_same_machine_readable_report(tmp_path: Path) -> None:
    output = tmp_path / "phase15-report.json"

    assert main(["experiment", "--manifest", str(MANIFEST), "--output", str(output)]) == 0

    written = json.loads(output.read_text(encoding="utf-8"))
    assert written == evaluate_experiment(MANIFEST, root=ROOT)
    assert written["passed"] is True
