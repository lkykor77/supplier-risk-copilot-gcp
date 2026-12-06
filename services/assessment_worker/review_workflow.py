"""Human-in-the-Loop Reviewer Workflow (approve / edit / reject + immutable audit log + finalization gate)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .models import VALID_VERDICTS, AssessmentRun, AuditLogEntry, ControlFinding, Verdict
from .scoring import compute_assessment_scores, score_control


class ReviewWorkflowError(ValueError):
    """Raised when a review transition violates HITL governance rules."""


def _find_finding(run: AssessmentRun, finding_id: str) -> ControlFinding:
    for f in run.findings:
        if f.id == finding_id:
            return f
    raise ReviewWorkflowError(f"Finding '{finding_id}' not found in assessment '{run.id}'.")


def _assert_mutable(run: AssessmentRun) -> None:
    if run.status == "FINALIZED":
        raise ReviewWorkflowError("Assessment is already FINALIZED and immutable.")


def approve_finding(run: AssessmentRun, finding_id: str, reviewer_id: str, note: str = "") -> ControlFinding:
    _assert_mutable(run)
    if not reviewer_id.strip():
        raise ReviewWorkflowError("reviewer_id is required.")

    finding = _find_finding(run, finding_id)
    before = {"verdict": finding.verdict, "review_status": finding.review_status}

    finding.review_status = "APPROVED"
    finding.reviewed_by = reviewer_id.strip()
    finding.reviewer_note = note.strip()

    run.audit_log.append(
        AuditLogEntry(
            id=str(uuid.uuid4()),
            tenant_id=run.tenant_id,
            assessment_id=run.id,
            finding_id=finding.id,
            actor_id=reviewer_id.strip(),
            action="APPROVE_FINDING",
            before_state=before,
            after_state={"verdict": finding.verdict, "review_status": finding.review_status},
            reason=note.strip(),
        )
    )
    return finding


def edit_finding(
    run: AssessmentRun,
    finding_id: str,
    reviewer_id: str,
    new_verdict: Verdict,
    reviewer_note: str,
    new_follow_ups: list[str] | None = None,
) -> ControlFinding:
    _assert_mutable(run)
    if not reviewer_id.strip():
        raise ReviewWorkflowError("reviewer_id is required.")
    if not reviewer_note.strip():
        raise ReviewWorkflowError("A non-empty reviewer_note is mandatory when editing an AI finding.")
    if new_verdict not in VALID_VERDICTS:
        raise ReviewWorkflowError(f"Invalid verdict '{new_verdict}'.")

    finding = _find_finding(run, finding_id)
    before = {
        "verdict": finding.verdict,
        "risk_score": finding.risk_score,
        "review_status": finding.review_status,
        "suggested_follow_ups": list(finding.suggested_follow_ups),
    }

    finding.verdict = new_verdict
    finding.risk_score = score_control(new_verdict)
    finding.review_status = "EDITED"
    finding.reviewed_by = reviewer_id.strip()
    finding.reviewer_note = reviewer_note.strip()
    if new_follow_ups is not None:
        finding.suggested_follow_ups = [q.strip() for q in new_follow_ups if q.strip()]

    # Recompute assessment scores deterministically after reviewer edit
    scores = compute_assessment_scores(run.findings)
    run.overall_risk_score = scores.overall_risk_score
    run.confirmed_gap_score = scores.confirmed_gap_score
    run.uncertainty_score = scores.uncertainty_score

    run.audit_log.append(
        AuditLogEntry(
            id=str(uuid.uuid4()),
            tenant_id=run.tenant_id,
            assessment_id=run.id,
            finding_id=finding.id,
            actor_id=reviewer_id.strip(),
            action="EDIT_FINDING",
            before_state=before,
            after_state={
                "verdict": finding.verdict,
                "risk_score": finding.risk_score,
                "review_status": finding.review_status,
                "suggested_follow_ups": list(finding.suggested_follow_ups),
            },
            reason=reviewer_note.strip(),
        )
    )
    return finding


def reject_finding(run: AssessmentRun, finding_id: str, reviewer_id: str, reason: str) -> ControlFinding:
    _assert_mutable(run)
    if not reviewer_id.strip() or not reason.strip():
        raise ReviewWorkflowError("reviewer_id and non-empty reason are required to reject a finding.")

    finding = _find_finding(run, finding_id)
    before = {"verdict": finding.verdict, "review_status": finding.review_status}

    finding.review_status = "REJECTED"
    finding.reviewed_by = reviewer_id.strip()
    finding.reviewer_note = reason.strip()

    run.audit_log.append(
        AuditLogEntry(
            id=str(uuid.uuid4()),
            tenant_id=run.tenant_id,
            assessment_id=run.id,
            finding_id=finding.id,
            actor_id=reviewer_id.strip(),
            action="REJECT_FINDING",
            before_state=before,
            after_state={"verdict": finding.verdict, "review_status": finding.review_status},
            reason=reason.strip(),
        )
    )
    return finding


def finalize_assessment(run: AssessmentRun, reviewer_id: str, note: str = "") -> AssessmentRun:
    """Finalize assessment ONLY after every finding is APPROVED or EDITED; releases approved follow-ups."""
    _assert_mutable(run)
    if not reviewer_id.strip():
        raise ReviewWorkflowError("reviewer_id is required to finalize an assessment.")

    unresolved = [f.control_id for f in run.findings if f.review_status not in {"APPROVED", "EDITED"}]
    if unresolved:
        raise ReviewWorkflowError(
            f"Cannot finalize assessment while findings are unreviewed or rejected: {unresolved}"
        )

    scores = compute_assessment_scores(run.findings)
    run.overall_risk_score = scores.overall_risk_score
    run.confirmed_gap_score = scores.confirmed_gap_score
    run.uncertainty_score = scores.uncertainty_score
    run.status = "FINALIZED"
    run.finalized_by = reviewer_id.strip()
    run.finalized_at = datetime.now(timezone.utc).isoformat()

    # Release follow-up questions ONLY now that human review is complete
    released: list[dict] = []
    for f in run.findings:
        if f.verdict != "met":
            for q in f.suggested_follow_ups:
                released.append(
                    {
                        "tenant_id": run.tenant_id,
                        "submission_id": run.submission_id,
                        "control_id": f.control_id,
                        "question_text": q,
                        "priority": "HIGH" if f.weight >= 2.0 else "MEDIUM",
                        "approved_for_vendor": True,
                    }
                )
    run.approved_follow_ups_released = released

    run.audit_log.append(
        AuditLogEntry(
            id=str(uuid.uuid4()),
            tenant_id=run.tenant_id,
            assessment_id=run.id,
            finding_id=None,
            actor_id=reviewer_id.strip(),
            action="FINALIZE_ASSESSMENT",
            before_state={"status": "PENDING_REVIEW"},
            after_state={
                "status": "FINALIZED",
                "overall_risk_score": run.overall_risk_score,
                "released_follow_ups_count": len(released),
            },
            reason=note.strip(),
        )
    )
    return run
