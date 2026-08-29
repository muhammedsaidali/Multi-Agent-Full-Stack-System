"""Command-line entry point for reproducible project quality gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from evaluations.experiment import evaluate_experiment, write_experiment_report
from evaluations.generation import evaluate_generation_files
from evaluations.retrieval import evaluate_retrieval_files

ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    """Build the stable evaluation CLI."""

    parser = argparse.ArgumentParser(description="Run a project evaluation gate.")
    subparsers = parser.add_subparsers(dest="evaluation", required=True)
    retrieval = subparsers.add_parser("retrieval", help="run the Phase 08 retrieval gate")
    retrieval.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "evaluations" / "datasets" / "phase08_retrieval.jsonl",
    )
    retrieval.add_argument(
        "--run",
        type=Path,
        default=ROOT / "evaluations" / "retrieval" / "phase08_reference_run.jsonl",
    )
    generation = subparsers.add_parser("generation", help="run the Phase 09 generation gate")
    generation.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "evaluations" / "datasets" / "phase09_generation.jsonl",
    )
    experiment = subparsers.add_parser(
        "experiment", help="run a versioned Phase 15 composite regression gate"
    )
    experiment.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "evaluations" / "manifests" / "phase15_reference.json",
    )
    experiment.add_argument("--output", type=Path)
    generation.add_argument(
        "--run",
        type=Path,
        default=ROOT / "evaluations" / "generation" / "phase09_reference_run.jsonl",
    )
    return parser


def main(arguments: list[str] | None = None) -> int:
    """Execute the selected gate and return a CI-compatible status code."""

    parsed = build_parser().parse_args(arguments)
    if parsed.evaluation == "retrieval":
        retrieval_report = evaluate_retrieval_files(parsed.dataset, parsed.run)
        report_data = retrieval_report.to_dict()
        passed = retrieval_report.passed
    elif parsed.evaluation == "generation":
        generation_report = evaluate_generation_files(parsed.dataset, parsed.run)
        report_data = generation_report.to_dict()
        passed = generation_report.passed
    elif parsed.evaluation == "experiment":
        report_data = evaluate_experiment(parsed.manifest, root=ROOT)
        passed = bool(report_data["passed"])
        if parsed.output is not None:
            write_experiment_report(report_data, parsed.output)
    else:
        raise AssertionError("argparse returned an unknown evaluation")
    print(json.dumps(report_data, indent=2, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
