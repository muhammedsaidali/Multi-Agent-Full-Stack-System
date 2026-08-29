# Multi-Agent Full-Stack System

This repository is being rebuilt phase by phase from the frozen Agentic Multimodal Hybrid RAG prototype into the modular full-stack system defined in `Project Plan/Technical Project Plan.pdf`.

## Repository areas

- `apps/`: future API, worker, and web entry points.
- `packages/`: shared domain, storage, ingestion, retrieval, model, agent, and observability packages.
- `tests/`: unit, integration, end-to-end, evaluation, and security tests.
- `evaluations/`: labelled datasets and quality-evaluation workflows.
- `infrastructure/`: deployment, container, and database-migration assets.
- `scripts/`: repository automation and repeatable utilities.
- `legacy/`: the frozen Phase 00 Streamlit prototype.
- `baseline/`: fixtures, labelled questions, and measured prototype results.

Phases 01 through 14 established the complete secure application stack. Phase 15 adds reproducible evaluation, redacted tracing, model/retrieval diagnostics, and performance regression gates; the frozen prototype remains in `legacy/` only for historical baseline comparison.

## Python setup

Python 3.11 through 3.13 is supported. Runtime and development dependencies are intentionally separated:

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Contributors install the development extra instead:

```powershell
python -m pip install -r requirements-dev.txt
```

The root `pyproject.toml` is the dependency and Python-tooling source of truth. `legacy/requirements.txt` is retained only as the frozen Phase 00 dependency snapshot.

## Python quality checks

Run each control independently:

```powershell
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest
python -m pytest --cov --cov-report=term-missing
```

Run the complete local hook suite with a writable cache:

```powershell
$env:PRE_COMMIT_HOME = Join-Path (Get-Location) ".cache\pre-commit"
python -m pre_commit run --all-files
```

The hooks create isolated Python environments, so their interpreter and dependencies do not depend on a global Anaconda or system Python installation.

## Frontend validation setup

Phase 01 configures strict TypeScript and ESLint checks without implementing the Next.js application yet. Node.js 22 or newer is required.

```powershell
npm ci
npm run lint:frontend
npm run typecheck:frontend
```

## Shared repository tasks

The cross-platform task runner is the common local and CI interface:

```powershell
python scripts/tasks.py --list
python scripts/tasks.py validate
```

Copy `.env.example` to `.env` for local overrides. The template contains service
settings and blank credential fields, but no secret values. See `CONTRIBUTING.md`
for the phase workflow, test markers, and pull-request requirements.

## Local service stack

Copy `.env.example` to `.env`, set non-empty `STORAGE_ACCESS_KEY` and
`STORAGE_SECRET_KEY` values, then start PostgreSQL, MinIO, and Redis, apply the
database schema, and start the ingestion worker:

```powershell
docker compose --env-file .env -f infrastructure/compose.yaml up -d postgres minio redis
python -m alembic upgrade head
docker compose --env-file .env -f infrastructure/compose.yaml up -d worker
docker compose --env-file .env -f infrastructure/compose.yaml ps
```

PostgreSQL binds only to `127.0.0.1:5432`. MinIO's S3 endpoint and console bind
only to `127.0.0.1:9000` and `127.0.0.1:9001`, and Redis binds only to
`127.0.0.1:6379`. Application uploads use the configured bucket and never depend
on the application container's filesystem. Redis uses append-only persistence,
and the Celery worker runs the durable jobs recorded in PostgreSQL.

## Model gateway

Application code obtains model access through `packages.models.create_model_gateway()` or the lazy API dependency in `apps/api/dependencies.py`. Direct Ollama or LangChain model-client construction outside `packages/models/ollama_provider.py` is prohibited and checked by the test suite.

See `packages/models/README.md` for configuration, operations, retry behavior, controlled errors, and deterministic provider injection.

## Run the legacy prototype

Follow `legacy/README.md`, then run:

```powershell
streamlit run legacy/app.py
```
