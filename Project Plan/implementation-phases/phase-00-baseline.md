# Phase 00 - Baseline

Status: `Complete`
Branch: `phase-00/baseline`  
Depends on: Existing Streamlit prototype

## Outcome

Freeze the prototype and establish reproducible quality and latency measurements before architectural work begins.

## Scope

- Recover or initialize Git history, preserve the prototype, create `legacy-streamlit`, and tag `v0.1-prototype`.
- Confirm setup and exact Ollama models; align `README.md`, `Modelfile`, and code model names.
- Add `baseline/` fixtures: text, scanned, table, image-bearing, and conflicting PDFs; photograph and chart images.
- Add a JSON/JSONL baseline dataset covering factual, summary, comparison, visual, follow-up, unanswerable, prompt-injection, conflicting-evidence, and URL cases.
- Add a repeatable runner that records retrieved chunks, answers, expected source/page, latency, and known failures.

## Required verification

- TC-0.1 startup; TC-0.2 PDF indexing; TC-0.3 image analysis.
- TC-0.4 selected evidence; TC-0.5 hybrid fallback.
- TC-0.6 unanswerable behavior; TC-0.7 duplicate indexing; TC-0.8 restart/state-loss behavior.

## Exit gate

The prototype is tagged, all current capabilities are demonstrated, the dataset and runner are committed, and baseline outputs, latency, and defects are recorded.

Exit-gate evidence: `baseline/results/phase-00-test-report.md` and `baseline/results/full-baseline.json`.

Approved and merged through GitHub pull request #1 on 13 August 2026 (`d6f8e16`).

## Explicitly deferred

No architecture rewrite, persistence layer, new UI, agent graph, or production feature.
