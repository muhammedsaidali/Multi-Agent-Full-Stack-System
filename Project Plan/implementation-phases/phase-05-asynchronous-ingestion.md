# Phase 05 - Asynchronous Ingestion

Status: `Ready for review`
Branch: `phase-05/ingestion-worker`  
Depends on: Phase 04 complete

## Outcome

Heavy ingestion runs as durable, cancellable, idempotent background jobs.

## Scope

- Add Redis and a selected worker framework.
- Create an ingestion job before queueing and return its ID immediately.
- Track queued, validating, parsing, extracting, chunking, embedding, indexing, completed, failed, and cancelled behavior with progress.
- Add bounded transient retries, no retries for invalid inputs, cancellation, idempotency, failed-job handling, and worker health.

## Required verification

- TC-5.1 queue submission; TC-5.2 non-blocking upload; TC-5.3 stage progression.
- TC-5.4 worker unavailable; TC-5.5 recovery; TC-5.6 duplicate delivery.
- TC-5.7 temporary model failure; TC-5.8 permanent parse failure; TC-5.9 cancellation.

## Exit gate

API requests remain responsive and queued work survives worker restarts without duplicate output.

## Explicitly deferred

No full parser/OCR implementation, multimodal enrichment, or retrieval ranking.
