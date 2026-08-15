"""Tests for the MinIO object-storage adapter."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from typing import Any, cast

import pytest
from minio import Minio
from minio.error import S3Error

from packages.config import ObjectStorageSettings
from packages.storage import (
    MinioObjectStorage,
    ObjectNotFoundError,
    ObjectStorageError,
    create_minio_storage,
)


class FakeResponse(BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.released = False

    def release_conn(self) -> None:
        self.released = True


class FakeMinioClient:
    def __init__(self) -> None:
        self.bucket_exists_result = False
        self.made_buckets: list[str] = []
        self.objects: dict[tuple[str, str], bytes] = {}
        self.last_response: FakeResponse | None = None

    def bucket_exists(self, bucket: str) -> bool:
        return self.bucket_exists_result

    def make_bucket(self, bucket: str) -> None:
        self.made_buckets.append(bucket)

    def put_object(
        self,
        bucket: str,
        key: str,
        data: Any,
        length: int,
        *,
        content_type: str,
    ) -> SimpleNamespace:
        del content_type
        payload = data.read(length)
        self.objects[(bucket, key)] = payload
        return SimpleNamespace(etag="test-etag")

    def get_object(self, bucket: str, key: str) -> FakeResponse:
        try:
            payload = self.objects[(bucket, key)]
        except KeyError as error:
            raise _missing_error() from error
        self.last_response = FakeResponse(payload)
        return self.last_response

    def remove_object(self, bucket: str, key: str) -> None:
        self.objects.pop((bucket, key), None)

    def stat_object(self, bucket: str, key: str) -> SimpleNamespace:
        if (bucket, key) not in self.objects:
            raise _missing_error()
        return SimpleNamespace()

    def presigned_get_object(self, bucket: str, key: str, *, expires: timedelta) -> str:
        return f"http://minio.test/{bucket}/{key}?expires={int(expires.total_seconds())}"


def _missing_error() -> S3Error:
    return S3Error(None, "NoSuchKey", "missing", "resource", "request", "host")


def _storage(client: FakeMinioClient) -> MinioObjectStorage:
    return MinioObjectStorage(
        cast(Minio, client),
        bucket="test-files",
        clock=lambda: datetime(2026, 8, 15, 12, 0, tzinfo=UTC),
    )


def test_bucket_bootstrap_and_object_round_trip() -> None:
    client = FakeMinioClient()
    storage = _storage(client)

    storage.ensure_bucket()
    stored = storage.upload(
        key="workspace/document/hash.pdf",
        data=b"payload",
        content_type="application/pdf",
    )

    assert client.made_buckets == ["test-files"]
    assert stored.etag == "test-etag"
    assert stored.size_bytes == 7
    assert storage.exists(stored.key)
    assert storage.download(stored.key) == b"payload"
    assert client.last_response is not None
    assert client.last_response.closed
    assert client.last_response.released
    storage.delete(stored.key)
    assert storage.exists(stored.key) is False


def test_missing_download_is_a_controlled_domain_error() -> None:
    with pytest.raises(ObjectNotFoundError):
        _storage(FakeMinioClient()).download("workspace/missing.pdf")


def test_provider_failure_does_not_expose_sdk_error() -> None:
    client = FakeMinioClient()

    def unavailable(bucket: str) -> bool:
        raise ConnectionError(f"secret provider detail for {bucket}")

    client.bucket_exists = unavailable  # type: ignore[method-assign]
    with pytest.raises(ObjectStorageError, match="bucket is unavailable") as captured:
        _storage(client).ensure_bucket()
    assert "secret provider detail" not in str(captured.value)


def test_signed_url_has_deterministic_expiry_metadata() -> None:
    client = FakeMinioClient()
    storage = _storage(client)
    stored = storage.upload(key="a/file.pdf", data=b"data", content_type="application/pdf")

    signed = storage.create_signed_url(stored.key, expires_in=timedelta(minutes=5))

    assert signed.url.endswith("expires=300")
    assert signed.expires_at == datetime(2026, 8, 15, 12, 5, tzinfo=UTC)


def test_factory_maps_validated_endpoint_and_credentials() -> None:
    settings = ObjectStorageSettings(
        storage_endpoint="https://minio.example.test:9443",
        storage_access_key="access-key",
        storage_secret_key="secret-key",
        storage_bucket="test-files",
    )

    storage = create_minio_storage(settings)

    assert isinstance(storage, MinioObjectStorage)
