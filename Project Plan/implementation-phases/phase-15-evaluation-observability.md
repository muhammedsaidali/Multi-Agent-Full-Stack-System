# Phase 15 - Evaluation, Observability, and Performance

Status: `Ready for review`
Branch: `phase-15/evaluation-observability`  
Depends on: Phase 14 complete

## Outcome

Retrieval, generation, agents, latency, resource use, and failures are reproducibly measurable and diagnosable.

## Scope

- Trace each query and span planning, rewriting, retrieval, fusion, reranking, grading, multimodal work, synthesis, and verification.
- Add structured redacted logs, trace IDs, prompt/model/dataset versions, experiment configs, thresholds, reports, and failure taxonomy.
- Evaluate retrieval, generation, citation/refusal, routing/tool use, loop limits, throughput, latency, tokens, resources, and errors.

## Required verification

- TC-15.1 complete trace; TC-15.2 ranking diagnostics; TC-15.3 model usage.
- TC-15.4 failure trace; TC-15.5 reproducibility; TC-15.6 regression gate.
- TC-15.7 redaction; TC-15.8 concurrent load/no leakage.

## Initial performance gate

- Non-model API p95 < 300 ms; retrieval p95 < 1.5 s.
- First token < 8 s on documented local hardware.
- Controlled-load success >= 99%; cross-user leakage = 0.
- Citation correctness >= 95%; unsupported claims <= 5%.

## Exit gate

No release proceeds with a critical retrieval, grounding, security, or latency regression beyond agreed thresholds.
