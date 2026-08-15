"""Persistence adapters and transaction primitives."""

from packages.storage.database import (
    DatabaseHealth,
    SessionFactory,
    check_database_health,
    create_database_engine,
    create_session_factory,
    session_scope,
)
from packages.storage.minio_storage import MinioObjectStorage, create_minio_storage
from packages.storage.object_storage import (
    InMemoryObjectStorage,
    InvalidObjectKeyError,
    ObjectNotFoundError,
    ObjectStorage,
    ObjectStorageError,
    SignedObjectUrl,
    SignedUrlExpiredError,
    StoredObject,
    validate_object_key,
)
from packages.storage.upload_service import UploadResult, UploadService
from packages.storage.upload_validation import (
    FileSignatureMismatchError,
    UnsupportedFileTypeError,
    UploadTooLargeError,
    UploadValidationError,
    ValidatedUpload,
    generate_object_key,
    sanitize_filename,
    validate_upload,
)

__all__ = [
    "DatabaseHealth",
    "FileSignatureMismatchError",
    "InMemoryObjectStorage",
    "InvalidObjectKeyError",
    "MinioObjectStorage",
    "ObjectNotFoundError",
    "ObjectStorage",
    "ObjectStorageError",
    "SessionFactory",
    "SignedObjectUrl",
    "SignedUrlExpiredError",
    "StoredObject",
    "UnsupportedFileTypeError",
    "UploadResult",
    "UploadService",
    "UploadTooLargeError",
    "UploadValidationError",
    "ValidatedUpload",
    "check_database_health",
    "create_database_engine",
    "create_minio_storage",
    "create_session_factory",
    "generate_object_key",
    "sanitize_filename",
    "session_scope",
    "validate_object_key",
    "validate_upload",
]
