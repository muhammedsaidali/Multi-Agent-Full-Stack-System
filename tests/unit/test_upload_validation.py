"""TC-4.1 through TC-4.4 and TC-4.7 upload validation tests."""

from uuid import UUID

import pytest

from packages.storage import (
    FileSignatureMismatchError,
    UnsupportedFileTypeError,
    UploadTooLargeError,
    generate_object_key,
    sanitize_filename,
    validate_upload,
)

PDF_BYTES = b"%PDF-1.7\nminimal"
PNG_BYTES = b"\x89PNG\r\n\x1a\nminimal"
JPEG_BYTES = b"\xff\xd8\xff\xe0minimal"


@pytest.mark.parametrize(
    ("filename", "media_type", "payload", "extension"),
    [
        ("report.pdf", "application/pdf", PDF_BYTES, "pdf"),
        ("figure.png", "image/png", PNG_BYTES, "png"),
        ("photo.jpeg", "image/jpeg", JPEG_BYTES, "jpg"),
    ],
)
def test_valid_pdf_and_images_are_hashed(
    filename: str,
    media_type: str,
    payload: bytes,
    extension: str,
) -> None:
    validated = validate_upload(
        data=payload,
        original_filename=filename,
        declared_content_type=media_type,
        max_bytes=1024,
    )

    assert validated.data == payload
    assert validated.canonical_extension == extension
    assert validated.size_bytes == len(payload)
    assert len(validated.sha256) == 64


def test_executable_renamed_to_pdf_is_rejected_by_signature() -> None:
    with pytest.raises(FileSignatureMismatchError):
        validate_upload(
            data=b"MZ\x90\x00executable",
            original_filename="malware.pdf",
            declared_content_type="application/pdf",
            max_bytes=1024,
        )


def test_extension_and_mime_must_agree() -> None:
    with pytest.raises(UnsupportedFileTypeError):
        validate_upload(
            data=PNG_BYTES,
            original_filename="figure.pdf",
            declared_content_type="image/png",
            max_bytes=1024,
        )


def test_oversized_file_is_rejected() -> None:
    with pytest.raises(UploadTooLargeError):
        validate_upload(
            data=PDF_BYTES,
            original_filename="report.pdf",
            declared_content_type="application/pdf",
            max_bytes=len(PDF_BYTES) - 1,
        )


def test_unsafe_filename_is_sanitized_but_never_used_in_key() -> None:
    safe_name = sanitize_filename("../../private.pdf")
    key = generate_object_key(
        workspace_id=UUID("00000000-0000-0000-0000-000000000001"),
        document_id=UUID("00000000-0000-0000-0000-000000000002"),
        sha256="a" * 64,
        canonical_extension="pdf",
    )

    assert safe_name == "private.pdf"
    assert "private" not in key
    assert ".." not in key
    assert key.endswith(f"/{'a' * 64}.pdf")


def test_same_filename_with_different_content_has_different_hash() -> None:
    first = validate_upload(
        data=PDF_BYTES,
        original_filename="same.pdf",
        declared_content_type="application/pdf",
        max_bytes=1024,
    )
    second = validate_upload(
        data=PDF_BYTES + b"changed",
        original_filename="same.pdf",
        declared_content_type="application/pdf",
        max_bytes=1024,
    )

    assert first.sha256 != second.sha256
