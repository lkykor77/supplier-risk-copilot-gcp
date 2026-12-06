"""Domain models and strict input validation for the Vendor Portal."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB hard cap per file

ALLOWED_EXTENSIONS = {".pdf", ".json"}
ALLOWED_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".json": "application/json",
}

SubmissionType = Literal["annual", "incident_update"]
VALID_SUBMISSION_TYPES = {"annual", "incident_update"}

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class ValidationError(ValueError):
    """Raised when vendor input fails security or schema validation."""


@dataclass(frozen=True)
class UploadRequest:
    filename: str
    content_type: str
    size_bytes: int


@dataclass(frozen=True)
class ValidatedUpload:
    original_filename: str
    safe_filename: str
    content_type: str
    size_bytes: int


def sanitize_filename(raw_filename: str) -> str:
    """Strip directory components, path traversal, and unsafe characters."""
    if not raw_filename or "\x00" in raw_filename:
        raise ValidationError("Invalid filename.")

    # Reject explicit path traversal attempts before stripping
    if ".." in raw_filename or "/" in raw_filename or "\\" in raw_filename:
        raise ValidationError("Filename must not contain path separators or traversal segments.")

    base = os.path.basename(raw_filename).strip()
    if not base or base.startswith("."):
        raise ValidationError("Filename must not be empty or hidden.")

    ext = Path(base).suffix.lower()
    stem = Path(base).stem
    safe_stem = _SAFE_NAME_RE.sub("_", stem).strip("._-") or "document"
    safe_name = f"{safe_stem[:80]}{ext}"
    return safe_name


def validate_upload_request(req: UploadRequest) -> ValidatedUpload:
    """Validate file extension, MIME type, filename safety, and byte size."""
    safe_name = sanitize_filename(req.filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}."
        )

    expected_mime = ALLOWED_CONTENT_TYPES[ext]
    normalized_mime = (req.content_type or "").split(";")[0].strip().lower()
    if normalized_mime != expected_mime:
        raise ValidationError(
            f"Content-Type '{req.content_type}' does not match extension '{ext}' "
            f"(expected '{expected_mime}')."
        )

    if not isinstance(req.size_bytes, int) or req.size_bytes <= 0:
        raise ValidationError("File size must be a positive integer.")
    if req.size_bytes > MAX_UPLOAD_BYTES:
        raise ValidationError(
            f"File size {req.size_bytes} bytes exceeds maximum allowed ({MAX_UPLOAD_BYTES} bytes)."
        )

    return ValidatedUpload(
        original_filename=req.filename.strip(),
        safe_filename=safe_name,
        content_type=expected_mime,
        size_bytes=req.size_bytes,
    )


def validate_submission_type(submission_type: str) -> SubmissionType:
    if submission_type not in VALID_SUBMISSION_TYPES:
        raise ValidationError(
            f"Invalid submission_type '{submission_type}'. Allowed: {sorted(VALID_SUBMISSION_TYPES)}."
        )
    return submission_type  # type: ignore[return-value]


@dataclass
class Vendor:
    id: str
    name: str
    contact_email: str
    status: str = "ACTIVE"


@dataclass
class Submission:
    id: str
    tenant_id: str
    submission_type: str
    version_number: int = 1
    notes: str = ""
    status: str = "UPLOADING"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class DocumentRecord:
    id: str
    tenant_id: str
    submission_id: str
    original_filename: str
    content_type: str
    size_bytes: int
    gcs_uri: str
    scan_status: str = "PENDING_SCAN"
    scan_detail: str = ""
    ingest_status: str = "UPLOADING"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class FollowUpQuestion:
    id: str
    tenant_id: str
    submission_id: str
    control_id: str
    question_text: str
    priority: str = "MEDIUM"
    approved_for_vendor: bool = False
    status: str = "OPEN"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
