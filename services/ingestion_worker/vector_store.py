"""Versioned, tenant-isolated vector store (pgvector + RLS contract + in-memory implementation)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

from .models import DocumentChunk, IndexConfig


@dataclass(frozen=True)
class RetrievalHit:
    chunk: DocumentChunk
    score: float


def _cosine_similarity(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class VersionedVectorStore(Protocol):
    def register_index_version(self, config: IndexConfig, activate: bool = False) -> None: ...
    def activate_index_version(self, index_version: str) -> None: ...
    def get_active_index_version(self) -> str: ...
    def has_succeeded_run(
        self, tenant_id: str, document_id: str, gcs_generation: str, index_version: str
    ) -> bool: ...
    def replace_document_chunks(
        self,
        tenant_id: str,
        document_id: str,
        gcs_generation: str,
        index_version: str,
        chunks: list[DocumentChunk],
        redaction_summary: dict[str, int],
    ) -> None: ...
    def record_failed_run(
        self,
        tenant_id: str,
        document_id: str,
        gcs_generation: str,
        index_version: str,
        error_message: str,
    ) -> None: ...
    def search(
        self,
        tenant_id: str,
        query_embedding: tuple[float, ...],
        top_k: int = 5,
        index_version: str | None = None,
        submission_id: str | None = None,
    ) -> list[RetrievalHit]: ...


class InMemoryVersionedVectorStore:
    """In-memory mirror of Cloud SQL pgvector + RLS + versioned index registry."""

    def __init__(self) -> None:
        self.index_versions: dict[str, IndexConfig] = {}
        self.active_version: str | None = None
        # key: (tenant_id, document_id, gcs_generation, index_version)
        self.runs: dict[tuple[str, str, str, str], dict] = {}
        self.chunks: list[DocumentChunk] = []

    def register_index_version(self, config: IndexConfig, activate: bool = False) -> None:
        self.index_versions[config.index_version] = config
        if activate or self.active_version is None:
            self.active_version = config.index_version

    def activate_index_version(self, index_version: str) -> None:
        if index_version not in self.index_versions:
            raise KeyError(f"Unknown index_version '{index_version}'.")
        self.active_version = index_version

    def get_active_index_version(self) -> str:
        if not self.active_version:
            raise RuntimeError("No active index_version registered.")
        return self.active_version

    def has_succeeded_run(
        self, tenant_id: str, document_id: str, gcs_generation: str, index_version: str
    ) -> bool:
        run = self.runs.get((tenant_id, document_id, gcs_generation, index_version))
        return bool(run and run["status"] == "SUCCEEDED")

    def replace_document_chunks(
        self,
        tenant_id: str,
        document_id: str,
        gcs_generation: str,
        index_version: str,
        chunks: list[DocumentChunk],
        redaction_summary: dict[str, int],
    ) -> None:
        if index_version not in self.index_versions:
            raise KeyError(f"Index version '{index_version}' must be registered before indexing.")

        # Enforce tenant_id integrity on every chunk before persisting
        for ch in chunks:
            if ch.tenant_id != tenant_id or ch.index_version != index_version:
                raise ValueError("Chunk tenant_id or index_version mismatch.")

        # Atomic replacement for the exact 4-tuple idempotency key
        self.chunks = [
            c
            for c in self.chunks
            if not (
                c.tenant_id == tenant_id
                and c.document_id == document_id
                and c.gcs_generation == gcs_generation
                and c.index_version == index_version
            )
        ]
        self.chunks.extend(chunks)
        self.runs[(tenant_id, document_id, gcs_generation, index_version)] = {
            "status": "SUCCEEDED",
            "chunk_count": len(chunks),
            "redaction_summary": dict(redaction_summary),
        }

    def record_failed_run(
        self,
        tenant_id: str,
        document_id: str,
        gcs_generation: str,
        index_version: str,
        error_message: str,
    ) -> None:
        self.runs[(tenant_id, document_id, gcs_generation, index_version)] = {
            "status": "FAILED",
            "error_message": error_message,
        }

    def search(
        self,
        tenant_id: str,
        query_embedding: tuple[float, ...],
        top_k: int = 5,
        index_version: str | None = None,
        submission_id: str | None = None,
    ) -> list[RetrievalHit]:
        """Strictly filters by tenant_id + index_version (plus optional submission_id)."""
        if not tenant_id:
            raise ValueError("tenant_id is required for retrieval.")
        version = index_version or self.get_active_index_version()

        hits: list[RetrievalHit] = []
        for chunk in self.chunks:
            if chunk.tenant_id != tenant_id:
                continue
            if chunk.index_version != version:
                continue
            if submission_id is not None and chunk.submission_id != submission_id:
                continue
            score = _cosine_similarity(query_embedding, chunk.embedding)
            hits.append(RetrievalHit(chunk=chunk, score=score))

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]
