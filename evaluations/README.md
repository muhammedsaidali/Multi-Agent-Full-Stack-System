# Evaluations

Versioned datasets and deterministic runners provide quality gates independently of application code.

Run the Phase 08 labelled retrieval benchmark:

```powershell
python -m evaluations.run_evaluation retrieval
```

The command exits non-zero when the hybrid run misses a threshold, fails refusal behavior, or does not measurably outperform both dense-only and sparse-only baselines. Hosted Qdrant acceptance can write the same JSONL run contract and reuse this gate.

Run the Phase 09 labelled grounded-generation benchmark:

```powershell
python -m evaluations.run_evaluation generation
```

The generation command enforces exact evidence/document/page citation correctness, supported-claim
completeness, unsupported-claim rate, correct refusal rate, and the expected safe decision for every
mandatory Phase 09 test case.
