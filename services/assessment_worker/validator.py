"""Strict schema and verbatim citation validator (fail-closed against hallucinations)."""

from __future__ import annotations

import re
from typing import Any

from services.ingestion_worker.models import DocumentChunk

from .models import VALID_VERDICTS, Citation

_WS_RE = re.compile(r"\s+")


class FindingValidationError(ValueError):
    """Raised when a model finding fails schema, verdict, or verbatim citation validation."""


def _normalize_ws(text: str) -> str:
    return _WS_RE.sub(" ", text).strip().lower()


def validate_and_ground_finding(
    raw: dict[str, Any],
    expected_control_id: str,
    retrieved_chunks: list[DocumentChunk],
) -> tuple[str, str, list[Citation], float, list[str]]:
    """Validate structured JSON finding and verify every citation verbatim against retrieved chunks.

    Returns: (verdict, rationale, verified_citations, confidence, suggested_follow_ups)
    Raises FindingValidationError on any schema or citation violation.
    """
    control_id = raw.get("control_id")
    if control_id != expected_control_id:
        raise FindingValidationError(
            f"control_id mismatch: expected '{expected_control_id}', got '{control_id}'."
        )

    verdict = str(raw.get("verdict", "")).strip().lower().replace(" ", "_")
    if verdict not in VALID_VERDICTS:
        raise FindingValidationError(
            f"Invalid verdict '{raw.get('verdict')}'. Must be one of {sorted(VALID_VERDICTS)}."
        )

    rationale = str(raw.get("rationale", "")).strip()
    if not rationale:
        raise FindingValidationError("rationale must be a non-empty string.")

    try:
        confidence = float(raw.get("confidence", -1))
    except (TypeError, ValueError) as exc:
        raise FindingValidationError("confidence must be a float in [0.0, 1.0].") from exc
    if not (0.0 <= confidence <= 1.0):
        raise FindingValidationError(f"confidence {confidence} out of bounds [0.0, 1.0].")

    raw_follow_ups = raw.get("suggested_follow_ups", [])
    if not isinstance(raw_follow_ups, list) or not all(isinstance(q, str) for q in raw_follow_ups):
        raise FindingValidationError("suggested_follow_ups must be a list of strings.")
    follow_ups = [q.strip() for q in raw_follow_ups if q.strip()]

    raw_citations = raw.get("citations")
    if not isinstance(raw_citations, list):
        raise FindingValidationError("citations must be a list.")

    # Rule 1: Any substantive verdict MUST have >= 1 verified citation
    if verdict in {"met", "partially_met", "not_met"} and len(raw_citations) == 0:
        raise FindingValidationError(
            f"Verdict '{verdict}' rejected: at least one valid citation (document, page, verbatim quote) is required."
        )

    # Index retrieved chunks by (source_filename, page_number) for O(1) grounding checks
    chunks_by_doc_page: dict[tuple[str, int], list[str]] = {}
    for ch in retrieved_chunks:
        key = (ch.source_filename, ch.page_number)
        chunks_by_doc_page.setdefault(key, []).append(_normalize_ws(ch.content))

    verified_citations: list[Citation] = []
    for idx, c in enumerate(raw_citations):
        if not isinstance(c, dict):
            raise FindingValidationError(f"Citation #{idx} must be an object.")
        doc = str(c.get("document", "")).strip()
        quote = str(c.get("quote", "")).strip()
        try:
            page = int(c.get("page"))  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise FindingValidationError(f"Citation #{idx} page must be an integer.") from exc

        if not doc or not quote or page < 1:
            raise FindingValidationError(f"Citation #{idx} missing document, valid page (>=1), or quote.")

        candidate_texts = chunks_by_doc_page.get((doc, page))
        if not candidate_texts:
            raise FindingValidationError(
                f"Citation #{idx} rejected: ({doc}, page {page}) was not in the retrieved evidence."
            )

        norm_quote = _normalize_ws(quote)
        if not any(norm_quote in text for text in candidate_texts):
            raise FindingValidationError(
                f"Citation #{idx} rejected: quote not found verbatim on ({doc}, page {page})."
            )

        verified_citations.append(Citation(document=doc, page=page, quote=quote))

    return verdict, rationale, verified_citations, confidence, follow_ups
