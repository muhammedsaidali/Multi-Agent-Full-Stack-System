# Phase 13 - Next.js Frontend

Status: `Ready for review`

Branch: `phase-13/frontend`
Depends on: Phase 12 complete

## Outcome

Replace Streamlit with an accessible, responsive interface covering the complete user journey.

## Scope

- Build authentication and workspace dashboard flows.
- Build document library/upload/progress/failure/preview/delete/reindex/source-selection flows.
- Build streaming chat, agent-stage status, citations with page/image previews, stop/retry/feedback/export.
- Build retrieval inspector and evaluation dashboard from stable API contracts.

## Required verification

- TC-13.1 auth; TC-13.2 upload progress; TC-13.3 ingestion failure.
- TC-13.4 streaming; TC-13.5 agent stages; TC-13.6 citation interaction.
- TC-13.7 source selection; TC-13.8 stop; TC-13.9 responsiveness.
- TC-13.10 accessibility; TC-13.11 API error recovery.
- TC-13.12 browser E2E: register through feedback submission.

## Implementation checkpoints

- [x] Establish the Next.js App Router, responsive application shell, typed same-origin API boundary, shared UI primitives, strict frontend validation, unit tests, and Chromium smoke testing.
- [x] Implement authentication and workspace dashboard flows with HttpOnly FastAPI sessions and a server-side authenticated API proxy.
- [x] Implement the document lifecycle and source-selection flows, including upload progress, durable ingestion status/failure handling, reindex/cancel/delete actions, metadata preview, and ready-source selection.
- [x] Implement streaming chat, ordered agent-stage progress, retrieval-backed page citations and short-lived visual previews, durable stop, retry, feedback, conversation lifecycle, safe web opt-in, and Markdown export flows.
- [x] Implement latest-run and retrieval inspection views with durable status, ordered steps, candidate/decision/token metrics, selected-evidence ranks, and retryable diagnostic loading.
- [x] Complete responsive, accessibility, failure-recovery, and full register-to-feedback browser acceptance on desktop and mobile Chromium.

## Exit gate

The complete user journey passes automated browser testing on supported desktop and mobile widths.
