# Phase 11 Test Report

Date: 2026-08-24

Status: `Ready for review`

Branch: `phase-11/multi-agent-graph`

Pull request: [#12](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/pull/12)

Acceptance commit: `727882c`

Hosted validation: [GitHub Actions run 32712371345](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/actions/runs/32712371345)

## Implementation summary

- Added strict supervisor, research, synthesis, verification, failure, result, and ordered-trajectory contracts for a bounded tenant-scoped graph.
- Implemented the deterministic graph flow from authorization and memory loading through schema-constrained planning, parallel permitted research, evidence grading, bounded retry, synthesis, verification, citation validation, and result persistence.
- Added document, multimodal, and approved-web research branches; unused branches are skipped and web research remains disabled unless server-derived policy explicitly permits it.
- Connected production adapters to the Phase 02 model gateway, Phase 08 tenant-filtered hybrid retrieval, Phase 09 evidence-bound generation conventions, and Phase 10 bounded conversation memory.
- Enforced hard maxima of two retrieval attempts, one synthesis revision, five subqueries, twelve tool calls, and a configurable execution deadline.
- Added deterministic workspace/document scope validation, safe external-URL policy, exact evidence/citation checks, sanitized agent failures, and controlled partial or insufficient-evidence outcomes.
- Added in-memory and PostgreSQL checkpoint support with an explicit serializer allowlist, close/reopen recovery, and no repeated supervisor planning after resume.
- Added idempotent workspace-scoped `AgentRun` and ordered `AgentStep` persistence for the complete final trajectory.

## Mandatory test results

| Test | Result | Evidence |
|---|---|---|
| TC-11.1 factual route | Pass | A direct factual query selects document research once and skips multimodal and web agents. |
| TC-11.2 visual route | Pass | A visual plan invokes only the multimodal agent and returns visual evidence. |
| TC-11.3 comparison route | Pass | Two bounded comparison subqueries reach both selected research agents and their evidence is merged. |
| TC-11.4 no unnecessary web | Pass | A document-only route does not invoke web research even when the workspace policy permits web access. |
| TC-11.5 approved web only | Pass | Web research is skipped with an insufficient-evidence result when disabled and executes only when explicitly enabled; returned URLs pass deterministic HTTPS and public-host validation. |
| TC-11.6 weak-retrieval retry | Pass | Weak evidence causes one deterministic query rewrite and one second retrieval attempt. |
| TC-11.7 retry cap | Pass | Persistently weak evidence stops after exactly two retrieval attempts with a controlled insufficient-evidence result. |
| TC-11.8 unsupported claim | Pass | Unsupported first-draft evidence IDs cause one synthesis revision followed by verification. |
| TC-11.9 revision cap | Pass | A verifier requesting repeated revisions cannot exceed one revision or two synthesis calls. |
| TC-11.10 agent failure | Pass | A multimodal provider exception produces a sanitized failure and controlled partial answer from surviving document evidence. |
| TC-11.11 parallel research | Pass | Document and visual branches synchronize through a two-party barrier, proving concurrent graph execution before deterministic merge. |
| TC-11.12 checkpoint resume | Pass | In-memory and live PostgreSQL tests pause after planning, close the checkpointer, reopen it, and resume without calling the supervisor again. |
| TC-11.13 deterministic authorization | Pass | Unauthorized requested documents fail before planning; foreign-workspace and out-of-scope evidence are rejected before synthesis. |
| TC-11.14 ordered trajectory | Pass | Trajectory ordinals are unique and ascending, and live PostgreSQL persistence stores consecutive `AgentStep` sequence numbers ending in `persist_result`. |

## Validation evidence

Local validation at acceptance commit `727882c`:

- Ruff lint: pass.
- Ruff formatting: pass across 244 files.
- MyPy strict mode: no issues in 115 source files.
- Pytest: 409 passed and nine opt-in live tests/modules skipped by default.
- Coverage: 85% repository total.
- Phase 08 retrieval and Phase 09 grounded-generation evaluation suites: pass.
- Frontend ESLint and strict TypeScript validation: pass.
- GitHub Actions structure and immutable action pins: pass.

Hosted pull-request validation in run `32712371345`:

- All four required checks passed on pull request #12.
- Python validation passed on Python 3.11 and 3.13; frontend validation passed.
- Live PostgreSQL acceptance passed after the Phase 11 repository import boundary was verified free of circular initialization.
- The live LangGraph test upgraded the database, paused after supervisor planning, closed and reopened the PostgreSQL checkpointer, resumed without replanning, and persisted the exact ordered trajectory.
- Existing conversation-memory, MinIO object-storage, Redis ingestion recovery, OCR document-processing, multimodal-processing, and pinned Qdrant hybrid-retrieval acceptances remained green.

## Commit checkpoints

- `d238f3a` - start Phase 11 multi-agent graph
- `10c7dcb` - add bounded LangGraph configuration
- `0b24582` - add bounded resumable multi-agent graph
- `073beb5` - add durable agent graph acceptance
- `f2f5b11` - connect graph to model and retrieval services
- `727882c` - decouple agent-run persistence imports

## Security, durability, and isolation review

- Authorization is an immutable, server-derived input; requested document IDs must be a subset of authorized IDs before any model or research call.
- Every local evidence item must retain the exact workspace and permitted document ownership; cross-workspace or unrequested evidence is rejected deterministically.
- Web execution requires explicit policy, and web evidence must use an absolute HTTPS URL that is not local, private, link-local, or otherwise unsafe.
- Model-produced plans, drafts, verifier decisions, and rewrites are schema constrained, while authorization, limits, evidence scope, citation validation, and persistence remain deterministic.
- Unsupported or nonexistent evidence identifiers cannot enter a final claim, and final citations are reconstructed only from approved merged evidence.
- Research exceptions are reduced to sanitized agent-level failures; stack traces and provider details do not enter the application result.
- Retrieval attempts, revisions, subqueries, tool calls, and execution time are bounded independently so retry loops cannot grow without limit.
- The PostgreSQL checkpointer uses a restricted serializer and a request-derived thread identity, enabling durable resume without replaying completed planning.
- Final run and step writes are workspace scoped and idempotent, with an exact consecutive execution order retained for audit.

## Files and components changed

- `packages/agent_graph/`: contracts, graph state/reducers, deterministic nodes, security controls, checkpointing, dependencies, production adapters, and final-result persistence.
- `packages/storage/repositories/agent_runs.py`: idempotent workspace-scoped run and ordered-step persistence.
- `packages/config/settings.py` and `.env.example`: typed Phase 11 limits, graph version, deadline, and quality threshold.
- `pyproject.toml`: bounded LangGraph and PostgreSQL-checkpoint dependencies plus strict typing configuration.
- `tests/unit/`: contract, settings, workflow, adapter, security, persistence, retry, failure, concurrency, and resume coverage for TC-11.1 through TC-11.14.
- `tests/integration/test_agent_graph_acceptance.py`: live PostgreSQL close/reopen checkpoint and ordered-trajectory acceptance.
- `.github/workflows/ci.yml`: live Phase 11 checkpoint acceptance in the existing service gate.

## Known limitations and deferred work

- Docker and a dedicated PostgreSQL test database are unavailable on this workstation, so live checkpoint restart acceptance is enforced by GitHub Actions.
- The current approved-web adapter defines a strict boundary and validates downstream evidence URLs; a concrete external search provider and its allowlist administration remain deployment choices.
- Provider-specific token/cost telemetry, distributed traces, alerting, and quality dashboards belong to Phase 15.
- HTTP authentication, endpoint contracts, streaming, rate limits, and API dependency wiring are explicitly deferred to Phase 12.
- User-facing orchestration progress and citation rendering are deferred to the Phase 13 frontend.

## Review outcome

Pull request #12 is mergeable and all required local and hosted checks pass. Phase 11 satisfies its bounded routing, selective parallel research, deterministic authorization, retry/revision limits, failure handling, durable resume, citation validation, and ordered-trajectory exit gates and is ready for mentor review. It must be approved and merged before Phase 12 begins.
