"""TC-14.14 centralized secret-redaction tests."""

from packages.observability import redact_log_text, safe_exception_summary


def test_common_secret_forms_and_url_credentials_are_redacted() -> None:
    raw = (
        "password=hunter2 api_key: abc123 Authorization=Bearer opaque.token "
        "https://alice:supersecret@example.com/data"
    )

    redacted = redact_log_text(raw)

    for secret in ("hunter2", "abc123", "opaque.token", "alice", "supersecret"):
        assert secret not in redacted
    assert redacted.count("[REDACTED]") >= 5


def test_exception_summary_blocks_multiline_log_injection_and_bounds_length() -> None:
    summary = safe_exception_summary(
        RuntimeError(f"token={'x' * 3_000}\nforged=critical password=tail-secret")
    )

    assert summary.startswith("RuntimeError: token=[REDACTED]")
    assert "\n" not in summary
    assert "tail-secret" not in summary
    assert len(summary) <= 2_100
