# Implementation Phases

This directory converts `../Technical Project Plan.pdf` into phase-sized work packets. The PDF remains the canonical specification when a detail in these files is ambiguous.

## Operating rule

Work on exactly one phase at a time. A phase may move to `Complete` only when:

- Every mandatory test for that phase passes.
- The complete existing test suite still passes.
- Formatting and type checks pass.
- No critical security issue or hardcoded secret remains.
- Documentation and evidence are updated.
- The mentor approves the phase.

Do not begin the next phase before the current phase is approved and merged.

## Status values

- `Not started`
- `In progress`
- `Ready for review`
- `Complete`
- `Blocked`

## Strict implementation order

| Phase | Work packet | Primary outcome | Status |
|---:|---|---|---|
| 00 | [Baseline](phase-00-baseline.md) | Frozen, measurable prototype | Ready for review |
| 01 | [Repository foundation](phase-01-repository-foundation.md) | Modular monorepo and quality controls | Not started |
| 02 | [Configuration and model gateway](phase-02-configuration-model-gateway.md) | Mockable, configured model access | Not started |
| 03 | [PostgreSQL persistence](phase-03-postgresql-persistence.md) | Durable, tenant-owned domain state | Not started |
| 04 | [Object storage](phase-04-object-storage.md) | Secure, persistent file handling | Not started |
| 05 | [Asynchronous ingestion](phase-05-asynchronous-ingestion.md) | Durable, non-blocking ingestion jobs | Not started |
| 06 | [Document processing](phase-06-document-processing.md) | Page-traceable parsing and chunking | Not started |
| 07 | [Multimodal processing](phase-07-multimodal-processing.md) | Searchable, retained visual evidence | Not started |
| 08 | [Hybrid retrieval](phase-08-hybrid-retrieval.md) | Measured dense/sparse retrieval and reranking | Not started |
| 09 | [Grounded generation](phase-09-grounded-generation.md) | Evidence-bound answers and valid citations | Not started |
| 10 | [Conversation memory](phase-10-conversation-memory.md) | Durable, isolated multi-turn context | Not started |
| 11 | [Multi-agent graph](phase-11-multi-agent-graph.md) | Bounded, resumable LangGraph orchestration | Not started |
| 12 | [FastAPI backend](phase-12-fastapi-backend.md) | Stable, versioned API contracts | Not started |
| 13 | [Next.js frontend](phase-13-nextjs-frontend.md) | Complete browser user journey | Not started |
| 14 | [Security hardening](phase-14-security-hardening.md) | Authorization, upload, URL, and prompt defenses | Not started |
| 15 | [Evaluation and observability](phase-15-evaluation-observability.md) | Measurable quality, traces, and performance | Not started |
| 16 | [Deployment](phase-16-deployment.md) | Reproducible, recoverable deployment | Not started |

## Critical dependency chain

Reliable data -> traceable ingestion -> measured retrieval -> grounded generation -> bounded agent orchestration -> secure API -> full-stack interface -> evaluation and deployment.

## Per-phase workflow

1. Create the phase branch named in its work packet.
2. Change the phase status to `In progress`.
3. Implement only the listed scope.
4. Add unit and integration tests, plus phase-specific test types.
5. Run the complete test suite and record output.
6. Update documentation and the phase report.
7. Open a pull request and complete review fixes.
8. Obtain mentor approval, merge, and mark the phase `Complete`.
9. Start the next phase only after step 8.

## Required phase report

Each phase handoff must record the branch, pull request, implementation summary, tests added, unit/integration/end-to-end/security/evaluation results, evidence, known limitations, files changed, and mentor-review readiness.

## Final acceptance

After Phase 16, run the fresh-environment acceptance workflow from the PDF: register, create a workspace, ingest text/scanned/visual sources, validate citations and follow-ups, test comparisons/refusals/prompt injection, inspect traces and rankings, submit feedback, restart services, and verify persistence plus cross-account isolation.
