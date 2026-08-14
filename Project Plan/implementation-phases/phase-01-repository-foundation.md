# Phase 01 - Repository Foundation

Status: `Ready for review`
Branch: `phase-01/repository-foundation`  
Depends on: Phase 00 complete

## Outcome

Create a modular monorepo and enforce quality controls without implementing new RAG behavior.

## Scope

- Create the target `apps/`, `packages/`, `tests/`, `evaluations/`, `infrastructure/`, and `scripts/` layout.
- Move the prototype into `legacy/`.
- Add `pyproject.toml`, separated runtime/dev dependencies, strict Python type checking, Ruff, Pytest, coverage, and pre-commit.
- Initialize strict TypeScript and ESLint for the future frontend.
- Add a shared task runner, environment template, CI, contribution guide, PR template, and test markers.

## Required verification

- TC-1.1 clean install; TC-1.2 Ruff lint; TC-1.3 formatting.
- TC-1.4 type checking; TC-1.5 Pytest runner.
- TC-1.6 frontend lint/typecheck; TC-1.7 CI validation.

## Exit gate

A clean clone installs and passes linting, formatting, type checking, tests, and frontend validation using documented commands.

Local acceptance evidence is recorded in [phase-01-test-report.md](phase-01-test-report.md). TC-1.7 remains pending until the pull request is opened and its hosted GitHub Actions jobs pass.

## Explicitly deferred

No model gateway, database, ingestion, retrieval, API feature, or frontend feature.
