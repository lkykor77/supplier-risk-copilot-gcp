"""Domain models for structured control findings, citations, assessments, and immutable audit logs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

Verdict = Literal["met", "partially_met", "not_met", "insufficient_evidence"]
VALID_VERDICTS = frozenset({"met", "partially_met", "not_met", "insufficient_evidence"})

ReviewStatus = Literal["PENDING_REVIEW", "APPROVED", "EDITED", "REJECTED"]
AssessmentStatus = Literal["PENDING_REVIEW", "FINALIZED"]


@dataclass(frozen=True)
class Citation:
    document: str
    page: int
    quote: str


@dataclass
class ControlFinding:
    id: str
    control_id: str
    iso_27001: str
    nist_csf: str
    gdpr_article: str
    weight: float
    verdict: Verdict
    rationale: str
    risk_score: float  # Authoritative deterministic score (0..100 for this control)
    citations: list[Citation]
    confidence: float
    suggested_follow_ups: list[str]
    review_status: ReviewStatus = "PENDING_REVIEW"
    reviewed_by: str | None = None
    reviewer_note: str = ""
    retries_used: int = 0


@dataclass(frozen=True)
class AuditLogEntry:
    id: str
    tenant_id: str
    assessment_id: str
    finding_id: str | None
    actor_id: str
    action: Literal["APPROVE_FINDING", "EDIT_FINDING", "REJECT_FINDING", "FINALIZE_ASSESSMENT"]
    before_state: dict[str, Any]
    after_state: dict[str, Any]
    reason: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class AssessmentRun:
    id: str
    tenant_id: str
    submission_id: str
    model_provider: str
    model_name: str
    prompt_version: str
    index_version: str
    findings: list[ControlFinding]
    overall_risk_score: float = 0.0
    confirmed_gap_score: float = 0.0
    uncertainty_score: float = 0.0
    status: AssessmentStatus = "PENDING_REVIEW"
    finalized_by: str | None = None
    finalized_at: str | None = None
    approved_follow_ups_released: list[dict[str, Any]] = field(default_factory=list)
    audit_log: list[AuditLogEntry] = field(default_factory=list)
