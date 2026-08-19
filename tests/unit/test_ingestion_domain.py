"""Tests for the durable Phase 05 ingestion lifecycle model."""

from packages.domain import Base, IngestionJobStatus, IngestionStage


def test_ingestion_status_and_stage_values_match_the_phase_contract() -> None:
    assert {status.value for status in IngestionJobStatus} == {
        "queued",
        "running",
        "completed",
        "failed",
        "cancelled",
    }
    assert [stage.value for stage in IngestionStage] == [
        "queued",
        "validating",
        "parsing",
        "extracting",
        "chunking",
        "embedding",
        "indexing",
        "completed",
        "failed",
        "cancelled",
    ]


def test_new_ingestion_job_has_safe_lifecycle_defaults() -> None:
    jobs = Base.metadata.tables["ingestion_jobs"]

    assert jobs.c.status.default is not None
    assert jobs.c.status.default.arg is IngestionJobStatus.QUEUED
    assert jobs.c.stage.default is not None
    assert jobs.c.stage.default.arg is IngestionStage.QUEUED
    assert jobs.c.progress_percent.default is not None
    assert jobs.c.progress_percent.default.arg == 0
    assert jobs.c.attempt_count.default is not None
    assert jobs.c.attempt_count.default.arg == 0
    assert jobs.c.max_attempts.default is not None
    assert jobs.c.max_attempts.default.arg == 4
