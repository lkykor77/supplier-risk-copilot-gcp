"""Deterministic risk scoring separating confirmed control gaps from evidence uncertainty."""

from __future__ import annotations

from dataclasses import dataclass

from .models import ControlFinding, Verdict

# Authoritative penalty rubric (0 = no risk, 100 = maximum risk)
VERDICT_RISK_PENALTY: dict[Verdict, float] = {
    "met": 0.0,
    "partially_met": 50.0,
    "insufficient_evidence": 85.0,
    "not_met": 100.0,
}


@dataclass(frozen=True)
class RiskScoreBreakdown:
    overall_risk_score: float
    confirmed_gap_score: float
    uncertainty_score: float


def score_control(verdict: Verdict) -> float:
    return VERDICT_RISK_PENALTY[verdict]


def compute_assessment_scores(findings: list[ControlFinding]) -> RiskScoreBreakdown:
    """Compute weighted overall risk score plus separate confirmed-gap vs. uncertainty components."""
    if not findings:
        return RiskScoreBreakdown(0.0, 0.0, 0.0)

    total_weight = sum(f.weight for f in findings)
    if total_weight <= 0:
        return RiskScoreBreakdown(0.0, 0.0, 0.0)

    confirmed_num = 0.0
    uncertainty_num = 0.0

    for f in findings:
        penalty = score_control(f.verdict)
        if f.verdict == "insufficient_evidence":
            uncertainty_num += penalty * f.weight
        else:
            confirmed_num += penalty * f.weight

    confirmed_score = round(confirmed_num / total_weight, 2)
    uncertainty_score = round(uncertainty_num / total_weight, 2)
    overall = round((confirmed_num + uncertainty_num) / total_weight, 2)
    return RiskScoreBreakdown(
        overall_risk_score=overall,
        confirmed_gap_score=confirmed_score,
        uncertainty_score=uncertainty_score,
    )
