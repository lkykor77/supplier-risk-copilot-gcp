"""Page-bounded, section-aware chunking preserving full document/page/section provenance."""

from __future__ import annotations

import hashlib
import re

from .models import DocumentChunk, IndexConfig, IngestionEvent, ParsedPage

# Matches Markdown headings, numbered policy headings (e.g. "4.2 Incident Response"),
# "Section 3: Access Control", or short ALL-CAPS section headers.
_HEADING_PATTERNS = (
    re.compile(r"^#{1,4}\s+(.+)$"),
    re.compile(r"^((?:Section|Clause|Article)\s+\d+(?:\.\d+)*[:.\-\s]+.+)$", re.IGNORECASE),
    re.compile(r"^(\d+(?:\.\d+){0,3}\.?\s+[A-Z][A-Za-z0-9 /&,()\-]{2,80})$"),
    re.compile(r"^([A-Z][A-Z0-9 /&,()\-]{4,70})$"),
)


def detect_section_heading(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 100:
        return None
    for pattern in _HEADING_PATTERNS:
        m = pattern.match(stripped)
        if m:
            candidate = m.group(1).strip()
            # Exclude lines that look like full prose sentences ending in a period
            if candidate.endswith(".") and len(candidate.split()) > 6:
                return None
            return candidate
    return None


def _split_text_with_offsets(text: str, chunk_size: int, chunk_overlap: int) -> list[tuple[int, int, str]]:
    """Split text into overlapping windows, preferring paragraph/sentence boundaries."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be >= 0 and < chunk_size.")

    n = len(text)
    if n == 0:
        return []
    if n <= chunk_size:
        return [(0, n, text.strip())] if text.strip() else []

    windows: list[tuple[int, int, str]] = []
    start = 0
    while start < n:
        hard_end = min(start + chunk_size, n)
        end = hard_end

        # Try snapping back to a clean paragraph, newline, or sentence boundary in the last 30%
        if hard_end < n:
            search_floor = start + int(chunk_size * 0.7)
            for sep in ("\n\n", "\n", ". ", " "):
                pos = text.rfind(sep, search_floor, hard_end)
                if pos != -1:
                    end = pos + len(sep)
                    break

        snippet = text[start:end].strip()
        if snippet:
            windows.append((start, end, snippet))

        if end >= n:
            break
        next_start = max(end - chunk_overlap, start + 1)
        start = next_start

    return windows


def chunk_pages(
    event: IngestionEvent,
    pages: list[ParsedPage],
    config: IndexConfig,
    redacted_pages: set[int] | None = None,
) -> list[DocumentChunk]:
    """Chunk parsed pages without ever crossing page boundaries, inheriting section headings."""
    redacted_pages = redacted_pages or set()
    chunks: list[DocumentChunk] = []
    active_section = "General"
    chunk_index = 0

    for page in sorted(pages, key=lambda p: p.page_number):
        raw_text = (page.text or "").strip()
        if not raw_text:
            continue

        # Segment page text into (section_heading, block_text, block_offset) spans
        sections: list[tuple[str, str, int]] = []
        current_lines: list[str] = []
        block_start = 0
        cursor = 0

        for line in raw_text.splitlines(keepends=True):
            heading = detect_section_heading(line)
            if heading is not None:
                if current_lines:
                    sections.append((active_section, "".join(current_lines), block_start))
                    current_lines = []
                active_section = heading
                block_start = cursor
            current_lines.append(line)
            cursor += len(line)

        if current_lines:
            sections.append((active_section, "".join(current_lines), block_start))

        for section_heading, block_text, base_offset in sections:
            for rel_start, rel_end, snippet in _split_text_with_offsets(
                block_text, config.chunk_size_chars, config.chunk_overlap_chars
            ):
                sha = hashlib.sha256(snippet.encode("utf-8")).hexdigest()
                chunks.append(
                    DocumentChunk(
                        tenant_id=event.tenant_id,
                        submission_id=event.submission_id,
                        document_id=event.document_id,
                        source_filename=event.source_filename,
                        gcs_uri=event.gcs_uri,
                        gcs_generation=event.gcs_generation,
                        index_version=config.index_version,
                        page_number=page.page_number,
                        section_heading=section_heading,
                        chunk_index=chunk_index,
                        char_start=base_offset + rel_start,
                        char_end=base_offset + rel_end,
                        extraction_method=page.extraction_method,
                        content=snippet,
                        content_sha256=sha,
                        redacted=page.page_number in redacted_pages,
                    )
                )
                chunk_index += 1

    return chunks
