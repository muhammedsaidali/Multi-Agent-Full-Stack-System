"""Cross-platform repository task runner."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
NPM = "npm.cmd" if os.name == "nt" else "npm"

Command = tuple[str, ...]

PYTHON_VALIDATION: tuple[Command, ...] = (
    (PYTHON, "-m", "ruff", "check", "."),
    (PYTHON, "-m", "ruff", "format", "--check", "."),
    (PYTHON, "-m", "mypy"),
    (PYTHON, "-m", "pytest", "--cov", "--cov-report=term-missing"),
    (PYTHON, "scripts/validate_ci.py"),
)
FRONTEND_VALIDATION: tuple[Command, ...] = (
    (NPM, "run", "lint:frontend"),
    (NPM, "run", "typecheck:frontend"),
    (NPM, "run", "test:frontend"),
    (NPM, "run", "build:frontend"),
)

TASKS: dict[str, tuple[Command, ...]] = {
    "setup-runtime": ((PYTHON, "-m", "pip", "install", "-r", "requirements.txt"),),
    "setup-dev": (
        (PYTHON, "-m", "pip", "install", "-r", "requirements-dev.txt"),
        (NPM, "install"),
    ),
    "ci-install": (
        (PYTHON, "-m", "pip", "install", "-r", "requirements-dev.txt"),
        (NPM, "ci"),
    ),
    "lint": ((PYTHON, "-m", "ruff", "check", "."), (NPM, "run", "lint:frontend")),
    "format": ((PYTHON, "-m", "ruff", "format", "."),),
    "format-check": ((PYTHON, "-m", "ruff", "format", "--check", "."),),
    "typecheck": ((PYTHON, "-m", "mypy"), (NPM, "run", "typecheck:frontend")),
    "test": ((PYTHON, "-m", "pytest"),),
    "coverage": ((PYTHON, "-m", "pytest", "--cov", "--cov-report=term-missing"),),
    "pre-commit": ((PYTHON, "-m", "pre_commit", "run", "--all-files"),),
    "validate-python": PYTHON_VALIDATION,
    "validate-frontend": FRONTEND_VALIDATION,
    "validate": PYTHON_VALIDATION + FRONTEND_VALIDATION,
}


def run_task(task: str) -> None:
    """Run every command in a named task, stopping on the first failure."""
    for command in TASKS[task]:
        print(f"> {' '.join(command)}", flush=True)
        subprocess.run(command, cwd=ROOT, check=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", nargs="?", choices=sorted(TASKS))
    parser.add_argument("--list", action="store_true", help="List available task names")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.list:
        print("\n".join(sorted(TASKS)))
        return 0
    if args.task is None:
        print("Choose a task or pass --list.", file=sys.stderr)
        return 2
    run_task(args.task)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
