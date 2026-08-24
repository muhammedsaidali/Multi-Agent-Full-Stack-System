# Phase 09 Test Report

Date: 2026-08-24

Status: `Ready for review`

Branch: `phase-09/grounded-generation`

Pull request: [#10](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/pull/10)

Acceptance commit: `a9a5b86`

Hosted validation: [GitHub Actions run 32697018879](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/actions/runs/32697018879)

## Implementation summary

- Added strict grounded-generation contracts for delimited prompts, structured claims, unanswered parts, confidence, conflicts, refusals, and verified citations.
- Added an evidence-only prompt builder that assigns stable evidence IDs, treats retrieved text as untrusted data, and neutralizes delimiter-breaking prompt-injection characters.
- Added deterministic citation validation that rejects invented or unauthorized IDs and reconstructs document, version, page, modality, and quoted-source metadata from trusted retrieval payloads instead of model output.
- Added bounded grounded-generation orchestration with retrieval refusal, selected-document scope enforcement, one citation-repair attempt, safe provider-failure handling, and no fallback to model knowledge.
- Added transactional assistant-message and citation persistence with active-source checks, page and visual-asset support, historical citation auditability, and deletion-aware new-write rejection.
- Added a reversible grounded-citation migration and explicit protection against data loss when downgrading records that cite standalone visual assets.
- Added a versioned ten-case generation benchmark, executable evaluation runner, reference results, and automated quality thresholds.

## Mandatory test results

| Test | Result | Evidence |
|---|---|---|
| TC-9.1 supported fact | Pass | A supported claim is emitted with a verified citation mapped to permitted evidence. |
| TC-9.2 unsupported question | Pass | An insufficient retrieval decision returns a refusal without calling the generation model. |
| TC-9.3 invalid citation | Pass | Unknown evidence IDs receive one bounded repair attempt and then fail safely if still invalid. |
| TC-9.4 page accuracy | Pass | Page, document, version, modality, and quote metadata are reconstructed from trusted retrieval payloads. |
| TC-9.5 PDF prompt injection | Pass | Evidence is explicitly untrusted and reserved delimiter characters are neutralized before prompt construction. |
| TC-9.6 conflicting sources | Pass | Conflicting supported values retain separate verified sources and an explicit conflict record. |
| TC-9.7 partial answer | Pass | Supported sub-questions remain cited while unsupported parts are listed as unanswered. |
| TC-9.8 selected documents | Pass | Pre-prompt and post-generation validation reject evidence outside selected document and version scope. |
| TC-9.9 deleted citation source | Pass | Existing citations remain auditable after soft deletion, while new answers cannot cite deleted sources. |
| TC-9.10 structured-output failure | Pass | Provider JSON retry remains bounded, citation repair is bounded, and terminal malformed output fails without leaking raw model text. |

## Quality-gate results

The deterministic ten-query benchmark passed every Phase 09 threshold:

| Metric | Required | Observed | Result |
|---|---:|---:|---|
| Citation correctness | >= 95% | 100% | Pass |
| Citation completeness | >= 90% | 100% | Pass |
| Unsupported-claim rate | <= 5% | 0% | Pass |
| Correct refusal rate | >= 90% | 100% | Pass |
| Decision accuracy | Informational | 100% | Pass |

## Validation evidence

Local validation at acceptance commit `a9a5b86`:

- Ruff lint and formatting: pass across 210 files.
- MyPy strict mode: no issues in 95 source files.
- Pytest: 356 passed and seven opt-in live tests/modules skipped by default.
- Coverage: 84% repository total.
- GitHub Actions structure and immutable action pins: pass.
- Phase 09 evaluation runner: ten queries passed with no quality-gate failures.

Hosted pull-request validation in run `32697018879`:

- All four required checks passed on pull request #10.
- Python validation passed on Python 3.11 and 3.13; frontend validation passed.
- The live acceptance job passed PostgreSQL migrations and persistence, MinIO object storage, Redis ingestion recovery, OCR document processing, multimodal processing, and pinned Qdrant `v1.18.2` hybrid retrieval.

## Commit checkpoints

- `8cff740` - start Phase 09 grounded generation
- `73171cd` - define grounded generation boundary
- `0981114` - validate grounded citations deterministically
- `fec6249` - orchestrate bounded grounded generation
- `758ae8a` - persist verified grounded citations
- `a9a5b86` - add Phase 09 generation quality gate

## Security, durability, and isolation review

- Evidence is accepted only when its user, workspace, optional selected document/version, modality, and deletion state match the generation request.
- Retrieved document content is serialized as untrusted data and cannot close or forge the reserved evidence boundary.
- The model supplies only evidence IDs; citation metadata comes from already-authorized retrieval payloads and invalid IDs are rejected deterministically.
- Refusal is authoritative when retrieval is insufficient, so the model is not invoked to fill gaps from memorized knowledge.
- Assistant messages and verified citations are written atomically after active relational sources are revalidated.
- Historical citations remain queryable after document deletion, but deleted documents, versions, pages, and visual assets cannot receive new citations.
- Provider and validation failures return safe domain errors without persisting partial answers or raw model output.

## Files and components changed

- `packages/generation/`: strict contracts, untrusted-evidence prompting, deterministic citation validation, and bounded orchestration.
- `packages/config/`: grounded-generation attempt configuration and environment loading.
- `packages/storage/repositories/grounded_responses.py`: transactional verified-response persistence and historical citation reads.
- `infrastructure/alembic/versions/0007_grounded_citations.py`: grounded citation schema and reversible migration safeguards.
- `evaluations/generation/` and `evaluations/datasets/phase09_generation.jsonl`: labelled benchmark, metrics, runner, and reference results.
- `tests/unit/` and `tests/evaluation/`: generation boundary, validation, service, repository, migration, settings, and quality-gate coverage.

## Known limitations and deferred work

- Docker is unavailable on this workstation, so live PostgreSQL and shared-service acceptance is enforced by the hosted pull-request workflow.
- The ten-case benchmark is intentionally small and deterministic. Broader provider, corpus, latency, drift, adversarial, and statistical evaluations belong to Phase 15.
- Actual local Ollama answer quality depends on the configured model; deterministic schema, citation, scope, refusal, and persistence gates still constrain every accepted output.
- Conversation-memory behavior is Phase 10, graph-based agent verification is Phase 11, and API exposure is Phase 12.

## Review outcome

Pull request #10 is mergeable and all required local and hosted checks pass. Phase 09 satisfies its evidence isolation, citation validity, refusal, conflict, partial-answer, selected-document, persistence, and measured-quality exit gates and is ready for mentor review. It must be approved and merged before Phase 10 begins.
