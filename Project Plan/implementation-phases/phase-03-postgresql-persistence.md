# Phase 03 - PostgreSQL Persistence

Status: `Complete`
Branch: `phase-03/persistence`  
Depends on: Phase 02 complete

## Outcome

Replace global dictionaries with durable, typed, workspace-owned application state.

## Scope

- Model users, workspaces/members, documents/versions/pages, assets, ingestion jobs, conversations/messages/citations, agent runs/steps, and feedback.
- Add SQLAlchemy, Alembic, repositories, transactions, UUID public IDs, timestamps, selective soft deletion, and health checks.
- Require workspace ownership/filtering for all user data.

## Required verification

- TC-3.1 fresh migration; TC-3.2 rollback.
- TC-3.3 user; TC-3.4 workspace ownership/membership.
- TC-3.5 foreign keys; TC-3.6 transaction rollback.
- TC-3.7 restart persistence; TC-3.8 soft deletion; TC-3.9 workspace filtering.

## Exit gate

Users, workspaces, documents, and conversations survive API restarts without cross-workspace results.

Acceptance evidence is recorded in [phase-03-test-report.md](phase-03-test-report.md). Pull request #4 completed all four hosted checks and was merged into `main` at `917e5c5`.

## Explicitly deferred

No object upload implementation, worker queue, Qdrant retrieval, or authentication UI.
