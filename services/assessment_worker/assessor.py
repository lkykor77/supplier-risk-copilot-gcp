"""Assessment Engine: RAG retrieval -> structured JSON + verbatim citation verification -> deterministic scoring."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from services.ingestion_worker.embedder import EmbeddingProvider
from services.ingestion_worker.models import DocumentChunk
from services.ingestion_worker.vector_store import VersionedVectorStore
from services.model_router.interface import GenerationRequest, ModelProvider, SchemaValidationError

from .controls import DEFAULT_CONTROLS, SecurityControl
from .models import AssessmentRun, ControlFinding
from .scoring import compute_assessment_scores, score_control
from .validator import FindingValidationError, validate_and_ground_finding

PROMPT_VERSION = "gcp-assess-v1.0"
PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


def _load_template(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8")


def _format_evidence_blocks(chunks: list[DocumentChunk]) -> str:
    blocks: list[str] = []
    for idx, ch in enumerate(chunks, start=1):
        blocks.append(
            f"[Excerpt {idx} | document=\"{ch.source_filename}\" | page={ch.page_number} | section=\"{ch.section_heading}\"]\n"
            f"{ch.content}"
        )
    return "\n\n".join(blocks)


def _extract_json(raw_text: str) -> dict:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            text = "\n".join(lines[1:-1]).strip()
            if text.lower().startswith("json"):
                text = text[4:].strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemaValidationError(f"Invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SchemaValidationError("Expected a JSON object.")
    return parsed


class ControlAssessor:
    """Evaluates a supplier submission across controls with fail-closed citation grounding."""

    def __init__(
        self,
        store: VersionedVectorStore,
        embedder: EmbeddingProvider,
        provider: ModelProvider,
        controls: tuple[SecurityControl, ...] = DEFAULT_CONTROLS,
        top_k: int = 4,
        min_similarity: float = 0.05,
        max_retries: int = 2,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._provider = provider
        self._controls = controls
        self._top_k = top_k
        self._min_similarity = min_similarity
        self._max_retries = max_retries
        self._system_prompt = _load_template("assessment_system.txt")
        self._user_template = _load_template("assessment_control_user.txt")

    def assess_submission(
        self,
        tenant_id: str,
        submission_id: str,
        index_version: str | None = None,
        kill_switch_override: bool | None = None,
    ) -> AssessmentRun:
        active_ver = index_version or self._store.get_active_index_version()
        kill_switch = (
            kill_switch_override
            if kill_switch_override is not None
            else os.getenv("AI_ASSESSMENT_KILL_SWITCH", "false").lower() == "true"
        )
        if kill_switch:
            findings = [
                ControlFinding(
                    id=str(uuid.uuid4()),
                    control_id=c.control_id,
                    iso_27001=c.iso_27001,
                    nist_csf=c.nist_csf,
                    gdpr_article=c.gdpr_article,
                    weight=c.weight,
                    verdict="insufficient_evidence",
                    rationale="AI kill switch active — bypassed LLM inference; manual human-only review required.",
                    risk_score=score_control("insufficient_evidence"),
                    citations=[],
                    confidence=0.0,
                    suggested_follow_ups=[],
                    review_status="PENDING_REVIEW",
                )
                for c in self._controls
            ]
        else:
            findings = [
                self._assess_single_control(tenant_id, submission_id, control, active_ver)
                for control in self._controls
            ]

        scores = compute_assessment_scores(findings)
        return AssessmentRun(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            submission_id=submission_id,
            model_provider="human_only_kill_switch" if kill_switch else self._provider.provider_name,
            model_name="disabled" if kill_switch else self._provider.model_name,
            prompt_version=PROMPT_VERSION,
            index_version=active_ver,
            findings=findings,
            overall_risk_score=scores.overall_risk_score,
            confirmed_gap_score=scores.confirmed_gap_score,
            uncertainty_score=scores.uncertainty_score,
            status="PENDING_REVIEW",
        )

    def _assess_single_control(
        self,
        tenant_id: str,
        submission_id: str,
        control: SecurityControl,
        index_version: str,
    ) -> ControlFinding:
        query_vec = self._embedder.embed_texts([control.retrieval_query], task_type="RETRIEVAL_QUERY")[0]
        hits = self._store.search(
            tenant_id=tenant_id,
            query_embedding=query_vec,
            top_k=self._top_k,
            index_version=index_version,
            submission_id=submission_id,
        )
        relevant_chunks = [h.chunk for h in hits if h.score >= self._min_similarity]

        # Short-circuit: NEVER ask the LLM to guess when no relevant evidence was retrieved
        if not relevant_chunks:
            return ControlFinding(
                id=str(uuid.uuid4()),
                control_id=control.control_id,
                iso_27001=control.iso_27001,
                nist_csf=control.nist_csf,
                gdpr_article=control.gdpr_article,
                weight=control.weight,
                verdict="insufficient_evidence",
                rationale="No relevant evidence excerpts were retrieved for this control in the supplier packet.",
                risk_score=score_control("insufficient_evidence"),
                citations=[],
                confidence=1.0,
                suggested_follow_ups=[
                    f"Please provide documented evidence addressing {control.title} ({control.iso_27001} / {control.nist_csf}): {control.requirement}"
                ],
                review_status="PENDING_REVIEW",
            )

        base_prompt = (
            self._user_template.replace("{{control_id}}", control.control_id)
            .replace("{{title}}", control.title)
            .replace("{{iso_27001}}", control.iso_27001)
            .replace("{{nist_csf}}", control.nist_csf)
            .replace("{{gdpr_article}}", control.gdpr_article or "N/A")
            .replace("{{requirement}}", control.requirement)
            .replace("{{evidence_blocks}}", _format_evidence_blocks(relevant_chunks))
        )

        prompt = base_prompt
        last_error: str = ""

        for attempt in range(self._max_retries + 1):
            raw_text, _, _ = self._provider.generate_raw(
                GenerationRequest(system_prompt=self._system_prompt, user_prompt=prompt)
            )
            try:
                parsed = _extract_json(raw_text)
                verdict, rationale, citations, confidence, follow_ups = validate_and_ground_finding(
                    raw=parsed,
                    expected_control_id=control.control_id,
                    retrieved_chunks=relevant_chunks,
                )
                return ControlFinding(
                    id=str(uuid.uuid4()),
                    control_id=control.control_id,
                    iso_27001=control.iso_27001,
                    nist_csf=control.nist_csf,
                    gdpr_article=control.gdpr_article,
                    weight=control.weight,
                    verdict=verdict,  # type: ignore[arg-type]
                    rationale=rationale,
                    risk_score=score_control(verdict),  # type: ignore[arg-type]
                    citations=citations,
                    confidence=confidence,
                    suggested_follow_ups=follow_ups,
                    review_status="PENDING_REVIEW",
                    retries_used=attempt,
                )
            except (SchemaValidationError, FindingValidationError) as exc:
                last_error = str(exc)
                prompt = (
                    f"{base_prompt}\n\n"
                    f"[VALIDATION REPAIR REQUIRED: Your previous JSON response was rejected because: {last_error}. "
                    f"Fix the issue and return ONLY valid JSON. Copy quotes verbatim from <supplier_evidence>, "
                    f"or return verdict='insufficient_evidence' with citations=[].]"
                )

        # Fail closed after exhausting retries: never persist an ungrounded or unvalidated verdict
        return ControlFinding(
            id=str(uuid.uuid4()),
            control_id=control.control_id,
            iso_27001=control.iso_27001,
            nist_csf=control.nist_csf,
            gdpr_article=control.gdpr_article,
            weight=control.weight,
            verdict="insufficient_evidence",
            rationale=f"Automated assessment failed citation/schema validation after retries ({last_error}); escalated for human review.",
            risk_score=score_control("insufficient_evidence"),
            citations=[],
            confidence=0.0,
            suggested_follow_ups=[
                f"Manual review required: please clarify compliance with {control.title} ({control.iso_27001})."
            ],
            review_status="PENDING_REVIEW",
            retries_used=self._max_retries,
        )
