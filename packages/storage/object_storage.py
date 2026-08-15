"""Provider-neutral object-storage contract and deterministic test adapter."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable
from urllib.parse import parse_qs, quote, unquote, urlparse


class ObjectStorageError(RuntimeError):
    """Base class for controlled object-storage failures."""


class InvalidObjectKeyError(ObjectStorageError):
    """Raised when a key could escape or ambiguously address the bucket."""


class ObjectNotFoundError(ObjectStorageError):
    """Raised when a requested object does not exist."""


class SignedUrlExpiredError(ObjectStorageError):
    """Raised when an in-memory signed URL is no longer valid."""


@dataclass(frozen=True, slots=True)
class StoredObject:
    """Provider-neutral metadata returned after a successful upload."""

    key: str
    size_bytes: int
    etag: str
    content_type: str


@dataclass(frozen=True, slots=True)
class SignedObjectUrl:
    """A temporary object URL and its absolute UTC expiry."""

    url: str
    expires_at: datetime


@runtime_checkable
class ObjectStorage(Protocol):
    """Operations required from local, cloud, and deterministic storage providers."""

    def upload(self, *, key: str, data: bytes, content_type: str) -> StoredObject: ...

    def download(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...

    def create_signed_url(self, key: str, *, expires_in: timedelta) -> SignedObjectUrl: ...


def validate_object_key(key: str) -> str:
    """Accept only normalized relative POSIX-style storage keys."""

    normalized = key.strip()
    parts = normalized.split("/")
    if (
        not normalized
        or normalized.startswith("/")
        or "\\" in normalized
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise InvalidObjectKeyError("object key must be a normalized relative path")
    return normalized


class InMemoryObjectStorage:
    """Deterministic storage provider for isolated service and expiry tests."""

    def __init__(
        self,
        *,
        bucket: str,
        signing_key: bytes,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not bucket.strip():
            raise ValueError("bucket must not be empty")
        if not signing_key:
            raise ValueError("signing_key must not be empty")
        self._bucket = bucket
        self._signing_key = signing_key
        self._clock = clock or (lambda: datetime.now(UTC))
        self._objects: dict[str, tuple[bytes, str]] = {}

    def upload(self, *, key: str, data: bytes, content_type: str) -> StoredObject:
        normalized = validate_object_key(key)
        if not content_type.strip():
            raise ValueError("content_type must not be empty")
        payload = bytes(data)
        self._objects[normalized] = (payload, content_type)
        return StoredObject(
            key=normalized,
            size_bytes=len(payload),
            etag=hashlib.sha256(payload).hexdigest(),
            content_type=content_type,
        )

    def download(self, key: str) -> bytes:
        normalized = validate_object_key(key)
        try:
            return self._objects[normalized][0]
        except KeyError as error:
            raise ObjectNotFoundError("object was not found") from error

    def delete(self, key: str) -> None:
        self._objects.pop(validate_object_key(key), None)

    def exists(self, key: str) -> bool:
        return validate_object_key(key) in self._objects

    def create_signed_url(self, key: str, *, expires_in: timedelta) -> SignedObjectUrl:
        normalized = validate_object_key(key)
        if normalized not in self._objects:
            raise ObjectNotFoundError("object was not found")
        if expires_in <= timedelta(0):
            raise ValueError("expires_in must be positive")
        expires_at = self._clock() + expires_in
        expires = str(int(expires_at.timestamp()))
        encoded_key = quote(normalized, safe="")
        payload = f"{self._bucket}:{normalized}:{expires}".encode()
        signature = hmac.new(self._signing_key, payload, hashlib.sha256).hexdigest()
        return SignedObjectUrl(
            url=(f"memory://{self._bucket}/{encoded_key}?expires={expires}&signature={signature}"),
            expires_at=expires_at,
        )

    def resolve_signed_url(self, url: str) -> bytes:
        """Resolve a deterministic signed URL for before/after-expiry tests."""

        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        try:
            expires = query["expires"][0]
            signature = query["signature"][0]
        except (KeyError, IndexError) as error:
            raise ObjectStorageError("signed URL is malformed") from error
        key = unquote(parsed.path.removeprefix("/"))
        if parsed.scheme != "memory" or parsed.netloc != self._bucket:
            raise ObjectStorageError("signed URL targets another storage provider")
        payload = f"{self._bucket}:{key}:{expires}".encode()
        expected = hmac.new(self._signing_key, payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ObjectStorageError("signed URL signature is invalid")
        if self._clock().timestamp() >= int(expires):
            raise SignedUrlExpiredError("signed URL has expired")
        return self.download(key)
