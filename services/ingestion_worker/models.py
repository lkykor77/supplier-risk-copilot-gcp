"""Data contracts for event-driven ingestion, provenance metadata, and versioned indexing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ExtractionMethod = Literal["pymupdf", "document_ai_eu", "json_parser", "text_parser"]


class TransientIngestionError(RuntimeError):
    """Retryable infrastructure/API error (429, 503, DB timeout) -> Workflows backoff."""


class PermanentIngestionError(ValueError):
    """Non-retryable document/data error (corrupt PDF, quarantined file) -> immediate DLQ."""


@dataclass(frozen=True)
class IndexConfig:
    """Versioned index specification; changing any parameter yields a new index_version."""

    version_tag: str
    chunk_size_chars: int = 800
    chunk_overlap_chars: int = 120
    embedding_model: str = "text-embedding-004"
    embedding_dim: int = 768

    @property
    def index_version(self) -> str:
        return (
            f"{self.version_tag}_c{self.chunk_size_chars}_o{self.chunk_overlap_chars}"
            f"_{self.embedding_model}_{self.embedding_dim}"
        )


@dataclass(frozen=True)
class IngestionEvent:
    """Eventarc/Pub/Sub payload — carries URIs and IDs only (never raw document text/PII)."""

    tenant_id: str
    submission_id: str
    document_id: str
    source_filename: str
    gcs_uri: str
    gcs_generation: str
    content_type: str
    scan_status: str = "CLEAN"


@dataclass(frozen=True)
class ParsedPage:
    """Single parsed page with unambiguous 1-based page number and extraction provenance."""

    page_number: int
    text: str
    extraction_method: ExtractionMethod


@dataclass(frozen=True)
class DocumentChunk:
    """Chunk with full traceability back to tenant, file, GCS generation, page, and section."""

    tenant_id: str
    submission_id: str
    document_id: str
    source_filename: str
    gcs_uri: str
    gcs_generation: str
    index_version: str
    page_number: int
    section_heading: str
    chunk_index: int
    char_start: int
    char_end: int
    extraction_method: ExtractionMethod
    content: str
    content_sha256: str
    redacted: bool = False
    embedding: tuple[float, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class IngestionResult:
    status: Literal["SUCCEEDED", "SKIPPED_IDEMPOTENT", "FAILED_PERMANENT"]
    index_version: str
    page_count: int = 0
    chunk_count: int = 0
    ocr_pages_count: int = 0
    redaction_summary: dict[str, int] = field(default_factory=dict)
    detail: str = ""
