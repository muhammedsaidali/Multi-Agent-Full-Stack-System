"""Keep the synthetic worker-recovery result honest about manual intervention."""

import hashlib
import json
from pathlib import Path


def test_worker_recovery_artifact_preserves_denominator_and_provenance() -> None:
    root = Path(__file__).resolve().parents[2]
    result = json.loads(
        (root / "evaluations/reports/benchmark-v2-worker-recovery-2026-11-04.json")
        .read_text(encoding="utf-8")
    )
    script = root / "scripts/benchmark_v2_worker_recovery.py"
    assert result["script_sha256"] == hashlib.sha256(script.read_bytes()).hexdigest()
    assert result["scope"] == "synthetic_one_page_pdfs_core_ingestion_only"
    assert result["document_count"] == 50
    assert sum(result[key] for key in ("completed", "failed", "queued", "running")) == 50
    assert result["completed"] == 50
    assert result["failed"] == 0
    assert result["completed_before_manual_recovery"] == 49
    assert result["manually_republished_running"] == 1
    assert result["attempts_gt_one"] == 1
    assert result["duplicate_delivery_attempt_delta"] == 0
