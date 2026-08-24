# Evaluations

Versioned datasets and deterministic runners provide quality gates independently of application code.

Run the Phase 08 labelled retrieval benchmark:

```powershell
python -m evaluations.run_evaluation retrieval
```

The command exits non-zero when the hybrid run misses a threshold, fails refusal behavior, or does not measurably outperform both dense-only and sparse-only baselines. Hosted Qdrant acceptance can write the same JSONL run contract and reuse this gate.
