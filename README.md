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

Phase 01 establishes repository structure and quality controls only. Product behavior remains in `legacy/` until later phases replace it.

## Run the legacy prototype

Follow `legacy/README.md`, then run:

```powershell
streamlit run legacy/app.py
```
