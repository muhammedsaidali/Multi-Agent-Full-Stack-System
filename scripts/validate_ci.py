"""Validate security-sensitive invariants in the GitHub Actions workflow."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
PINNED_ACTION = re.compile(r"^\s*uses:\s+[^@\s]+@([0-9a-f]{40})\s+#", re.MULTILINE)
ANY_ACTION = re.compile(r"^\s*uses:\s+", re.MULTILINE)


def validate_workflow(text: str) -> None:
    """Require expected jobs, minimal permissions, and immutable action pins."""
    assert "permissions:\n  contents: read" in text, "Workflow permissions must be read-only"
    assert "  python:" in text, "Python CI job is required"
    assert "  frontend:" in text, "Frontend CI job is required"
    assert 'RUN_MINIO_TESTS: "1"' in text, "Live MinIO acceptance is required"
    assert 'RUN_INGESTION_TESTS: "1"' in text, "Live ingestion acceptance is required"
    assert 'RUN_DOCUMENT_PROCESSING_TESTS: "1"' in text, (
        "Live document-processing acceptance is required"
    )
    assert "command -v tesseract" in text, "Hosted OCR runtime discovery is required"
    assert "timeout 180 apt-get" in text, "Hosted OCR installation must be time-bounded"
    assert "go install github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z" in text, (
        "MinIO CI must build the reviewed patched source release"
    )
    assert "redis:8.2.8-alpine" in text, "Redis CI image must use the reviewed release"
    action_count = len(ANY_ACTION.findall(text))
    pinned_count = len(PINNED_ACTION.findall(text))
    assert action_count > 0, "Workflow must use at least one action"
    assert pinned_count == action_count, "Every GitHub Action must be pinned to a commit SHA"


def main() -> int:
    validate_workflow(WORKFLOW.read_text(encoding="utf-8"))
    print("PASS: GitHub Actions workflow is structurally valid and SHA-pinned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
