"""Idempotent, event-driven Ingestion & Versioned Re-Indexing Pipeline."""

from __future__ import annotations

from dataclasses import replace

from .chunker import chunk_pages
from .embedder import EmbeddingProvider
from .models import (
    IndexConfig,
    IngestionEvent,
    IngestionResult,
    ParsedPage,
    PermanentIngestionError,
)
from .parser import DocumentParser
from .sdp import LocalSensitiveDataProtector, SensitiveDataProtector
from .vector_store import VersionedVectorStore


class IngestionPipeline:
    """Orchestrates: idempotency check -> parse/OCR -> SDP redact -> chunk -> embed -> index."""

    def __init__(
        self,
        parser: DocumentParser,
        embedder: EmbeddingProvider,
        store: VersionedVectorStore,
        sdp: SensitiveDataProtector | None = None,
    ) -> None:
        self._parser = parser
        self._embedder = embedder
        self._store = store
        self._sdp = sdp or LocalSensitiveDataProtector(mode="REDACT")

    def ingest(
        self,
        event: IngestionEvent,
        raw_bytes: bytes,
        config: IndexConfig,
        force_reindex: bool = False,
    ) -> IngestionResult:
        # 1. Fail-closed guard: never ingest quarantined or unscanned files
        if event.scan_status != "CLEAN":
            msg = f"Document {event.document_id} refused: scan_status='{event.scan_status}' (expected CLEAN)."
            self._store.record_failed_run(
                event.tenant_id, event.document_id, event.gcs_generation, config.index_version, msg
            )
            raise PermanentIngestionError(msg)

        # 2. Idempotency check on (tenant_id, document_id, gcs_generation, index_version)
        if not force_reindex and self._store.has_succeeded_run(
            event.tenant_id, event.document_id, event.gcs_generation, config.index_version
        ):
            return IngestionResult(
                status="SKIPPED_IDEMPOTENT",
                index_version=config.index_version,
                detail="Already indexed for this (document_id, gcs_generation, index_version).",
            )

        # 3. Parse / Hybrid OCR
        try:
            pages = self._parser.parse(raw_bytes, event.content_type)
        except PermanentIngestionError as exc:
            self._store.record_failed_run(
                event.tenant_id, event.document_id, event.gcs_generation, config.index_version, str(exc)
            )
            raise

        # 4. Sensitive Data Protection (detect & optionally redact per policy)
        protected_pages: list[ParsedPage] = []
        redacted_pages: set[int] = set()
        redaction_summary: dict[str, int] = {}
        ocr_pages_count = 0

        for page in pages:
            if page.extraction_method == "document_ai_eu":
                ocr_pages_count += 1
            sdp_res = self._sdp.protect(page.text)
            if sdp_res.redacted:
                redacted_pages.add(page.page_number)
            for info_type, count in sdp_res.findings_by_type.items():
                redaction_summary[info_type] = redaction_summary.get(info_type, 0) + count
            protected_pages.append(replace(page, text=sdp_res.text))

        # 5. Page-bounded, section-aware chunking with full provenance metadata
        chunks = chunk_pages(event, protected_pages, config, redacted_pages=redacted_pages)
        if not chunks:
            msg = f"No extractable text found in document {event.document_id}."
            self._store.record_failed_run(
                event.tenant_id, event.document_id, event.gcs_generation, config.index_version, msg
            )
            raise PermanentIngestionError(msg)

        # 6. Generate embeddings
        vectors = self._embedder.embed_texts([c.content for c in chunks], task_type="RETRIEVAL_DOCUMENT")
        embedded_chunks = [replace(chunk, embedding=vec) for chunk, vec in zip(chunks, vectors)]

        # 7. Atomic upsert into versioned, tenant-isolated vector store
        self._store.replace_document_chunks(
            tenant_id=event.tenant_id,
            document_id=event.document_id,
            gcs_generation=event.gcs_generation,
            index_version=config.index_version,
            chunks=embedded_chunks,
            redaction_summary=redaction_summary,
        )

        return IngestionResult(
            status="SUCCEEDED",
            index_version=config.index_version,
            page_count=len(protected_pages),
            chunk_count=len(embedded_chunks),
            ocr_pages_count=ocr_pages_count,
            redaction_summary=redaction_summary,
        )

    def reindex_documents(
        self,
        items: list[tuple[IngestionEvent, bytes]],
        new_config: IndexConfig,
        activate_on_success: bool = False,
    ) -> list[IngestionResult]:
        """Zero-downtime blue/green re-indexing into a new index_version."""
        self._store.register_index_version(new_config, activate=False)
        results: list[IngestionResult] = []
        for event, raw_bytes in items:
            results.append(self.ingest(event, raw_bytes, new_config, force_reindex=False))
        if activate_on_success:
            self._store.activate_index_version(new_config.index_version)
        return results
