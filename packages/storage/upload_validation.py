"""Secure upload validation, hashing, filename handling, and key generation."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import UUID


class UploadValidationError(ValueError):
    """Base class for controlled upload rejections."""


class UnsupportedFileTypeError(UploadValidationError):
    """Raised when extension or declared MIME type is unsupported."""


class FileSignatureMismatchError(UploadValidationError):
    """Raised when bytes do not match the claimed file type."""


class UploadTooLargeError(UploadValidationError):
    """Raised before hashing when the configured size limit is exceeded."""


@dataclass(frozen=True, slots=True)
class FileType:
    """One supported extension, MIME type, and binary signature."""

    canonical_extension: str
    media_type: str
    signatures: tuple[bytes, ...]


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """Validated immutable metadata and bytes ready for object storage."""

    data: bytes
    original_filename: str
    canonical_extension: str
    media_type: str
    size_bytes: int
    sha256: str


PDF = FileType("pdf", "application/pdf", (b"%PDF-",))
PNG = FileType("png", "image/png", (b"\x89PNG\r\n\x1a\n",))
JPEG = FileType("jpg", "image/jpeg", (b"\xff\xd8\xff",))

FILE_TYPES: dict[str, FileType] = {
    ".pdf": PDF,
    ".png": PNG,
    ".jpg": JPEG,
    ".jpeg": JPEG,
}

UNSAFE_FILENAME_CHARACTERS = re.compile(r"[^A-Za-z0-9._ -]+")


def sanitize_filename(filename: str) -> str:
    """Reduce an untrusted path to safe display metadata, never a storage key."""

    normalized = unicodedata.normalize("NFKC", filename).replace("\\", "/")
    basename = PurePosixPath(normalized).name
    safe = UNSAFE_FILENAME_CHARACTERS.sub("_", basename).strip(" .")
    if not safe:
        raise UploadValidationError("filename must contain a usable basename")
    return safe[:255]


def validate_upload(
    *,
    data: bytes,
    original_filename: str,
    declared_content_type: str,
    max_bytes: int,
) -> ValidatedUpload:
    """Validate size, extension, MIME, and signature before hashing accepted bytes."""

    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    payload = bytes(data)
    size_bytes = len(payload)
    if size_bytes > max_bytes:
        raise UploadTooLargeError(f"upload exceeds the {max_bytes}-byte limit")
    if not payload:
        raise UploadValidationError("upload must not be empty")

    safe_filename = sanitize_filename(original_filename)
    extension = PurePosixPath(safe_filename).suffix.lower()
    file_type = FILE_TYPES.get(extension)
    if file_type is None:
        raise UnsupportedFileTypeError("file extension is not supported")

    media_type = declared_content_type.partition(";")[0].strip().lower()
    if media_type != file_type.media_type:
        raise UnsupportedFileTypeError("declared MIME type does not match the extension")
    if not any(payload.startswith(signature) for signature in file_type.signatures):
        raise FileSignatureMismatchError("file signature does not match the claimed type")

    return ValidatedUpload(
        data=payload,
        original_filename=safe_filename,
        canonical_extension=file_type.canonical_extension,
        media_type=file_type.media_type,
        size_bytes=size_bytes,
        sha256=hashlib.sha256(payload).hexdigest(),
    )


def generate_object_key(
    *,
    workspace_id: UUID,
    document_id: UUID,
    sha256: str,
    canonical_extension: str,
) -> str:
    """Generate a tenant-scoped, content-addressed key without filename input."""

    normalized_hash = sha256.lower()
    if not re.fullmatch(r"[0-9a-f]{64}", normalized_hash):
        raise ValueError("sha256 must be 64 hexadecimal characters")
    extension = canonical_extension.lower().removeprefix(".")
    if extension not in {"pdf", "png", "jpg"}:
        raise ValueError("canonical_extension is unsupported")
    return (
        f"workspaces/{workspace_id}/documents/{document_id}/"
        f"{normalized_hash[:2]}/{normalized_hash}.{extension}"
    )
