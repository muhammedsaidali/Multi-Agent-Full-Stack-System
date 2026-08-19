"""Command-line entry point for reproducible project quality gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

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
    return parser


def main(arguments: list[str] | None = None) -> int:
    """Execute the selected gate and return a CI-compatible status code."""

    parsed = build_parser().parse_args(arguments)
    if parsed.evaluation != "retrieval":
        raise AssertionError("argparse returned an unknown evaluation")
    report = evaluate_retrieval_files(parsed.dataset, parsed.run)
    print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
