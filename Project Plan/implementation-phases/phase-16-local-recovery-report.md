# Local deployment recovery — 2026-09-29

## Changes

- Preserve PDF text ingestion when optional PDF-page vision enrichment exhausts
  response-validation retries or times out. Retain the visual and OCR with an
  explicit unavailable status, zero confidence, and no invented caption.
- Standalone image failures and provider connection failures remain retryable errors.
- Exclude environment secrets, model caches, and frontend build output from Docker
  build contexts.
- Follow-up PR: #19, `phase-16/deployment` into `main`.

## Verification

- 448 unit tests passed.
- 16 targeted multimodal processor/stage tests passed.
- Ruff lint and formatting checks passed for the changed processor and tests.
- Mypy passed for the changed processor.
- Local application HTTP response: 200; API liveness: healthy.
- API, web, PostgreSQL, Redis, Qdrant, and MinIO containers are healthy; worker runs.
- Groq structured-output connectivity check passed using synthetic text only.
- Live PDF reindex completed at 100% in one attempt; document status is `ready`.
  The run took approximately 20 minutes because local vision retries dominated.
  It retained nine text chunks, three ready visuals, and three unreadable visuals.
- Workspace/user/document/version-filtered local Qdrant text search returned four
  authorized candidates without the previous connection/collection failures.
- Full local Ollama chat verification hit the graph execution-time limit. A final
  grounded answer is therefore not yet verified.

## Release limitations

- Cloud document-answer verification requires explicit consent to share selected
  uploaded document excerpts with Groq; no document excerpts have been sent there
  during this verification.
- Fresh CI currently cannot download the pinned MinIO release. The registry rejects
  the pull before integration tests start; the local cached image remains usable.
- PR #19 remains a draft. This local recovery check does not certify all Phase 16
  staging, backup/restore, HTTPS, rollback, or clean-environment acceptance gates.
