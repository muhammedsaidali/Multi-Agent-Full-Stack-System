"""MinIO implementation of the provider-neutral object-storage contract."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import NoReturn
from urllib.parse import urlsplit

from minio import Minio
from minio.error import S3Error

from packages.config import ObjectStorageSettings
from packages.storage.object_storage import (
    ObjectNotFoundError,
    ObjectStorageError,
    SignedObjectUrl,
    StoredObject,
    validate_object_key,
)

_MISSING_CODES = frozenset({"NoSuchKey", "NoSuchObject", "NoSuchBucket"})


class MinioObjectStorage:
    """Store objects in a MinIO bucket while exposing only domain-safe failures."""

    def __init__(
        self,
        client: Minio,
        *,
        bucket: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not bucket.strip():
            raise ValueError("bucket must not be empty")
        self._client = client
        self._bucket = bucket
        self._clock = clock or (lambda: datetime.now(UTC))

    def ensure_bucket(self) -> None:
        """Create the configured bucket when it does not already exist."""

        try:
            if not self._client.bucket_exists(self._bucket):
                self._client.make_bucket(self._bucket)
        except Exception as error:
            raise ObjectStorageError("object-storage bucket is unavailable") from error

    def upload(self, *, key: str, data: bytes, content_type: str) -> StoredObject:
        normalized = validate_object_key(key)
        if not content_type.strip():
            raise ValueError("content_type must not be empty")
        payload = bytes(data)
        try:
            result = self._client.put_object(
                self._bucket,
                normalized,
                BytesIO(payload),
                len(payload),
                content_type=content_type,
            )
        except Exception as error:
            raise ObjectStorageError("object upload failed") from error
        return StoredObject(
            key=normalized,
            size_bytes=len(payload),
            etag=result.etag or hashlib.sha256(payload).hexdigest(),
            content_type=content_type,
        )

    def download(self, key: str) -> bytes:
        normalized = validate_object_key(key)
        try:
            response = self._client.get_object(self._bucket, normalized)
            try:
                return bytes(response.read())
            finally:
                response.close()
                response.release_conn()
        except Exception as error:
            self._raise_provider_error(error, operation="object download")

    def delete(self, key: str) -> None:
        normalized = validate_object_key(key)
        try:
            self._client.remove_object(self._bucket, normalized)
        except Exception as error:
            raise ObjectStorageError("object deletion failed") from error

    def exists(self, key: str) -> bool:
        normalized = validate_object_key(key)
        try:
            self._client.stat_object(self._bucket, normalized)
        except S3Error as error:
            if error.code in _MISSING_CODES:
                return False
            raise ObjectStorageError("object metadata lookup failed") from error
        except Exception as error:
            raise ObjectStorageError("object metadata lookup failed") from error
        return True

    def create_signed_url(self, key: str, *, expires_in: timedelta) -> SignedObjectUrl:
        normalized = validate_object_key(key)
        if expires_in <= timedelta(0):
            raise ValueError("expires_in must be positive")
        if not self.exists(normalized):
            raise ObjectNotFoundError("object was not found")
        try:
            url = self._client.presigned_get_object(
                self._bucket,
                normalized,
                expires=expires_in,
            )
        except Exception as error:
            raise ObjectStorageError("signed URL creation failed") from error
        return SignedObjectUrl(url=url, expires_at=self._clock() + expires_in)

    @staticmethod
    def _raise_provider_error(error: Exception, *, operation: str) -> NoReturn:
        if isinstance(error, S3Error) and error.code in _MISSING_CODES:
            raise ObjectNotFoundError("object was not found") from error
        raise ObjectStorageError(f"{operation} failed") from error


def create_minio_storage(settings: ObjectStorageSettings) -> MinioObjectStorage:
    """Build a MinIO adapter from validated settings without performing I/O."""

    endpoint = urlsplit(str(settings.storage_endpoint))
    if endpoint.scheme not in {"http", "https"} or not endpoint.netloc:
        raise ValueError("storage endpoint must be an absolute HTTP(S) URL")
    if endpoint.path not in {"", "/"} or endpoint.query or endpoint.fragment:
        raise ValueError("storage endpoint must not contain a path, query, or fragment")
    client = Minio(
        endpoint.netloc,
        access_key=settings.storage_access_key,
        secret_key=settings.storage_secret_key.get_secret_value(),
        secure=endpoint.scheme == "https",
    )
    return MinioObjectStorage(client, bucket=settings.storage_bucket)
