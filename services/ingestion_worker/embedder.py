"""Embedding provider adapters: Vertex AI EU (`text-embedding-004`) + deterministic local embedder."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

from .models import TransientIngestionError

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    @property
    def model_name(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed_texts(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[tuple[float, ...]]:
        ...


class VertexAiEuEmbedder:
    """Production Vertex AI text embeddings pinned strictly to an EU region."""

    def __init__(
        self,
        project_id: str,
        location: str = "europe-west4",
        model_name: str = "text-embedding-004",
        dimension: int = 768,
    ) -> None:
        if not location.startswith("europe-"):
            raise ValueError(f"EU residency violation: Vertex AI location must be EU, got '{location}'.")
        self._project_id = project_id
        self._location = location
        self._model_name = model_name
        self._dimension = dimension

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_texts(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[tuple[float, ...]]:  # pragma: no cover
        if not texts:
            return []
        try:
            import vertexai  # type: ignore[import-not-found]
            from vertexai.language_models import TextEmbeddingInput, TextEmbeddingModel  # type: ignore[import-not-found]

            vertexai.init(project=self._project_id, location=self._location)
            model = TextEmbeddingModel.from_pretrained(self._model_name)
            inputs = [TextEmbeddingInput(text=t, task_type=task_type) for t in texts]
            embeddings = model.get_embeddings(inputs, output_dimensionality=self._dimension)
            return [tuple(float(v) for v in e.values) for e in embeddings]
        except Exception as exc:
            raise TransientIngestionError(f"Vertex AI embedding call failed: {exc}") from exc


class LocalHashEmbedder:
    """Deterministic bag-of-words hashed embedder for offline tests & CI (zero external APIs)."""

    def __init__(self, dimension: int = 64, model_name: str = "local-hash-v1") -> None:
        self._dimension = dimension
        self._model_name = model_name

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_texts(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[tuple[float, ...]]:
        vectors: list[tuple[float, ...]] = []
        for text in texts:
            vec = [0.0] * self._dimension
            for tok in _TOKEN_RE.findall(text.lower()):
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                bucket = int.from_bytes(digest[:4], "big") % self._dimension
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[bucket] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append(tuple(v / norm for v in vec))
        return vectors
