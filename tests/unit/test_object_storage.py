"""Tests for the provider-neutral object-storage boundary."""

from datetime import UTC, datetime, timedelta

import pytest

from packages.storage import (
    InMemoryObjectStorage,
    InvalidObjectKeyError,
    ObjectNotFoundError,
    SignedUrlExpiredError,
)


def test_upload_download_exists_and_delete_round_trip() -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test-signing-key")

    stored = storage.upload(
        key="workspace/document/source.pdf", data=b"data", content_type="application/pdf"
    )

    assert stored.size_bytes == 4
    assert len(stored.etag) == 64
    assert storage.exists(stored.key)
    assert storage.download(stored.key) == b"data"
    storage.delete(stored.key)
    assert storage.exists(stored.key) is False
    with pytest.raises(ObjectNotFoundError):
        storage.download(stored.key)


@pytest.mark.parametrize("key", ["", "/root/file", "../file", "a/../file", "a//file", "a\\file"])
def test_unsafe_object_keys_are_rejected(key: str) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test-signing-key")

    with pytest.raises(InvalidObjectKeyError):
        storage.upload(key=key, data=b"data", content_type="application/pdf")


def test_signed_url_succeeds_before_and_fails_at_expiry() -> None:
    current = [datetime(2026, 8, 15, 12, 0, tzinfo=UTC)]
    storage = InMemoryObjectStorage(
        bucket="tests",
        signing_key=b"test-signing-key",
        clock=lambda: current[0],
    )
    storage.upload(key="a/file.pdf", data=b"signed", content_type="application/pdf")
    signed = storage.create_signed_url("a/file.pdf", expires_in=timedelta(seconds=10))

    assert storage.resolve_signed_url(signed.url) == b"signed"
    current[0] += timedelta(seconds=10)
    with pytest.raises(SignedUrlExpiredError):
        storage.resolve_signed_url(signed.url)
