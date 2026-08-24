# Phase 10 Test Report

Date: 2026-08-24

Status: `Ready for review`

Branch: `phase-10/conversation-memory`

Pull request: [#11](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/pull/11)

Acceptance commit: `dd1ff22`

Hosted validation: [GitHub Actions run 32699451837](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/actions/runs/32699451837)

## Implementation summary

- Extended the existing workspace-owned conversation foundation with active lists, title updates, soft deletion, and PostgreSQL row locking for concurrency-safe ordered message appends.
- Added reversible durable storage for bounded conversation summaries, standalone-query rewrites, and exact influencing-message records.
- Enforced composite workspace and conversation foreign keys so rewrite and influence records cannot cross conversation boundaries.
- Added strict contracts for eligible user/assistant memory, summaries, rewrite drafts, deterministic selections, and fully accounted memory contexts.
- Added safe standalone-query rewriting with contextual follow-up resolution, unrelated-topic preservation, exact influence validation, and controlled provider failure handling.
- Added escaped untrusted-memory prompts that exclude system/tool records, ignore malicious prior-message instructions, and keep conversation memory explicitly separate from retrieved document evidence.
- Added deterministic token estimation, newest-turn selection, incremental older-history summarization, hard context/summary budgets, and persisted restart reuse without repeated model calls.
- Added live PostgreSQL acceptance for the Phase 10 migration, restart durability, workspace isolation, influence provenance, and deleted-conversation behavior.

## Mandatory test results

| Test | Result | Evidence |
|---|---|---|
| TC-10.1 basic follow-up | Pass | `Who approved it?` is rewritten as a standalone project-budget query with the exact prior user and assistant message IDs. |
| TC-10.2 pronoun resolution | Pass | `Compare it with Document B` resolves `it` to Document A and records only the material source message. |
| TC-10.3 new-topic detection | Pass | An unrelated weather question is preserved verbatim and cannot inherit prior influences, even if the model proposes altered text. |
| TC-10.4 long conversation | Pass | Older turns become an incrementally persisted summary while the two newest messages remain under the configured 128-token test budget. |
| TC-10.5 restart persistence | Pass | SQLite restart-style sessions and live PostgreSQL engine recreation both restore summaries, rewrites, and influence order without new model calls. |
| TC-10.6 workspace isolation | Pass | Repository, service, composite foreign-key, unit, and live PostgreSQL paths reject a conversation under a foreign workspace ID. |
| TC-10.7 deleted conversation | Pass | Soft-deleted conversations and their memory become unavailable through normal conversation and rewrite paths while audit rows remain durable. |
| TC-10.8 memory poisoning | Pass | Delimiter-breaking instructions are JSON-escaped, memory is labelled untrusted data, and system/tool messages are rejected from conversational context. |

## Validation evidence

Local validation at acceptance commit `dd1ff22`:

- Ruff lint: pass.
- Ruff formatting: pass across 225 files.
- MyPy strict mode: no issues in 103 source files.
- Pytest: 377 passed and eight opt-in live tests/modules skipped by default.
- Coverage: 84% repository total.
- Phase 08 retrieval and Phase 09 grounded-generation evaluation suites: pass.
- GitHub Actions structure, immutable action pins, and environment-template secret checks: pass.

Hosted pull-request validation in run `32699451837`:

- All four required checks passed on pull request #11.
- Python validation passed on Python 3.11 and 3.13; frontend validation passed.
- The live acceptance job upgraded PostgreSQL through `0008_conversation_memory` and passed restart durability, ordered influence provenance, workspace isolation, and conversation deletion.
- Existing PostgreSQL persistence, MinIO object storage, Redis ingestion recovery, OCR document processing, multimodal processing, and pinned Qdrant `v1.18.2` hybrid retrieval remained green.

## Commit checkpoints

- `92f6d3a` - start Phase 10 conversation memory
- `0d925a3` - add durable conversation memory records
- `5fbd04d` - add safe standalone query rewriting
- `4e7df98` - orchestrate bounded conversation memory
- `cca987b` - add live conversation memory acceptance
- `dd1ff22` - keep memory budgets clear of secret naming

## Security, durability, and isolation review

- All normal reads and writes require explicit workspace and conversation identities; a mismatched workspace returns no conversation data.
- Summary, rewrite, and influence tables carry workspace ownership, and composite foreign keys bind source/influence messages to the same conversation.
- Only prior user and assistant messages may influence a rewrite; system and tool messages cannot enter the untrusted-memory prompt.
- New-topic rewrites deterministically preserve the current query and carry no prior influence IDs.
- Model-proposed influence IDs must belong to the permitted bounded history or summary provenance before persistence.
- Memory content is escaped inside reserved delimiters and repeatedly identified as contextual data rather than instructions or retrieved evidence.
- Context and summary budgets are typed, bounded, and exactly accounted before a memory context can be returned.
- Conversation deletion is authoritative for normal access while intentionally retaining auditable soft-deleted database history.

## Files and components changed

- `packages/memory/`: strict contracts, untrusted-memory prompts, query rewriting, token-bounded selection, incremental summarization, and persistent orchestration.
- `packages/domain/models.py`: conversation summary, query rewrite, and influence entities plus composite conversation keys.
- `packages/storage/repositories/conversations.py`: active listing, title updates, soft deletion, and locked ordered appends.
- `packages/storage/repositories/conversation_memory.py`: scoped summary/rewrite/influence persistence and restart reads.
- `infrastructure/alembic/versions/0008_conversation_memory.py`: reversible Phase 10 relational schema.
- `packages/config/`, `.env.example`: bounded context, recent-message, and summary configuration.
- `tests/unit/` and `tests/integration/`: TC-10.1 through TC-10.8, migration, repository, service, poisoning, and live PostgreSQL acceptance coverage.
- `.github/workflows/ci.yml`: live conversation-memory acceptance execution.

## Known limitations and deferred work

- Docker and a dedicated PostgreSQL test database are unavailable on this workstation, so the live migration/restart test is enforced by GitHub Actions.
- The deterministic token estimator is intentionally provider-neutral and conservative; provider-specific tokenizer calibration and prompt-cost telemetry belong to Phase 15.
- Rewrite and summary language quality still depends on the configured structured-output model, while scope, influence provenance, deletion, budgets, and safe failure remain deterministic.
- The Phase 12 API must invoke these conversation-memory services when it exposes chat endpoints and user-facing deletion/title operations.
- LangGraph supervision, specialized agents, tool routing, and graph retries are explicitly deferred to Phase 11.

## Review outcome

Pull request #11 is mergeable and all required local and hosted checks pass. Phase 10 satisfies its persistent follow-up, bounded-memory, restart, isolation, deletion, provenance, and poisoning-defense exit gates and is ready for mentor review. It must be approved and merged before Phase 11 begins.
