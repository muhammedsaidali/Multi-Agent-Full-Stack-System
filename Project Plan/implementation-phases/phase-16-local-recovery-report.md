# Local deployment recovery — 2026-09-29

## Changes

- Preserve PDF text ingestion when optional PDF-page vision enrichment exhausts
  response-validation retries or times out. Retain the visual and OCR with an
  explicit unavailable status, zero confidence, and no invented caption.
- Standalone image failures and provider connection failures remain retryable errors.
- Exclude environment secrets, model caches, and frontend build output from Docker
  build contexts.
- Follow-up PR: #19, `phase-16/deployment` into `main`.
- On 2026-09-30, add bounded Groq `retry-after` handling and explicit cloud
  rate-limit responses for both synthesis and document research. Update the npm
  lockfile for the high-severity brace-expansion and undici advisories.

## Verification

- 452 unit tests passed after the Groq rate-limit fixes.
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
  answer was later verified through the selected cloud provider.
- With the user's permission to send selected document excerpts to Groq, the
  cloud-backed production graph returned `answered` with one evidence item and
  one cited claim. Document contents and the API key were not printed in logs.
- `npm audit --audit-level=high` reports zero vulnerabilities after the
  lockfile-only update.

## Release limitations

- Fresh CI currently cannot download the pinned MinIO release. The registry rejects
  the pull before integration tests start; the local cached image remains usable.
- PR #19 remains a draft. This local recovery check does not certify all Phase 16
  staging, backup/restore, HTTPS, rollback, or clean-environment acceptance gates.
