# Phase 16 - Containerization and Deployment

Status: `Not started`  
Branch: `phase-16/deployment`  
Depends on: Phase 15 complete

## Outcome

The full system is reproducible, secure, observable, persistent, backed up, restorable, and safely rollback-capable.

## Scope

- Containerize web, API, worker, PostgreSQL, Qdrant, Redis, MinIO, model server, and reverse proxy.
- Add development/production images, non-root users, health/readiness checks, Compose, migrations, and durable volumes.
- Add HTTPS, secret management, backups/restores, Qdrant snapshots, object lifecycle, rollback, CI builds, and staging.
- Run all E2E, evaluation, and security suites against staging.

## Required verification

- TC-16.1 clean startup; TC-16.2 health/readiness; TC-16.3 persistent restart.
- TC-16.4 PostgreSQL restore; TC-16.5 Qdrant restore; TC-16.6 worker recovery.
- TC-16.7 API scaling; TC-16.8 secret protection; TC-16.9 HTTPS.
- TC-16.10 broken-release rollback without data loss.

## Exit gate

A fresh staging deployment passes the complete end-to-end, evaluation, and security suites, including backup/restore and rollback.

## Final handoff

Run the PDF's final acceptance test from a clean account and environment. The system is production-grade only when every acceptance criterion has recorded evidence.
