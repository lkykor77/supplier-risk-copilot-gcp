"""Data-driven control catalog mapping buyer controls to ISO 27001:2022, NIST CSF 2.0, and GDPR."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SecurityControl:
    control_id: str
    title: str
    requirement: str
    retrieval_query: str
    iso_27001: str
    nist_csf: str
    gdpr_article: str = ""
    weight: float = 1.0  # Higher weight = higher criticality


DEFAULT_CONTROLS: tuple[SecurityControl, ...] = (
    SecurityControl(
        control_id="CTL-01",
        title="Security Contact & Vulnerability Disclosure",
        requirement="The supplier identifies a dedicated security contact (e.g., security@) for incident and vulnerability reporting.",
        retrieval_query="security contact email vulnerability reporting incident escalation",
        iso_27001="A.5.6",
        nist_csf="GV.RR-02",
        gdpr_article="Art. 37",
        weight=1.0,
    ),
    SecurityControl(
        control_id="CTL-02",
        title="Documented Incident Response & GDPR 72h Breach Notification",
        requirement="The supplier maintains a documented incident response plan and commits to personal data breach notification within 72 hours.",
        retrieval_query="incident response plan breach notification 72 hours GDPR Article 33",
        iso_27001="A.5.24",
        nist_csf="RS.MA-01",
        gdpr_article="Art. 33",
        weight=2.0,
    ),
    SecurityControl(
        control_id="CTL-03",
        title="Administrator Multi-Factor Authentication (MFA)",
        requirement="The supplier enforces multi-factor authentication (MFA) for all administrator and privileged accounts.",
        retrieval_query="multi-factor authentication MFA administrator privileged accounts hardware token",
        iso_27001="A.8.5",
        nist_csf="PR.AA-03",
        gdpr_article="Art. 32",
        weight=2.0,
    ),
    SecurityControl(
        control_id="CTL-04",
        title="Periodic User Access Reviews",
        requirement="The supplier conducts and documents user access reviews at least annually.",
        retrieval_query="annual quarterly user access review privilege recertification",
        iso_27001="A.5.18",
        nist_csf="PR.AA-05",
        gdpr_article="Art. 32",
        weight=1.5,
    ),
    SecurityControl(
        control_id="CTL-05",
        title="Backup Restoration Testing",
        requirement="The supplier tests restoring backups at least annually to verify recovery integrity.",
        retrieval_query="backup restore test annual quarterly recovery immutable snapshots",
        iso_27001="A.8.13",
        nist_csf="PR.DS-11",
        gdpr_article="Art. 32",
        weight=1.5,
    ),
    SecurityControl(
        control_id="CTL-06",
        title="Encryption in Transit & At Rest",
        requirement="The supplier encrypts customer data in transit (TLS 1.2+/1.3) and at rest (AES-256 or equivalent).",
        retrieval_query="encryption at rest AES-256 encryption in transit TLS 1.3 KMS",
        iso_27001="A.8.24",
        nist_csf="PR.DS-01",
        gdpr_article="Art. 32",
        weight=2.0,
    ),
    SecurityControl(
        control_id="CTL-07",
        title="GDPR Data Processing Agreement & Sub-Processor Governance",
        requirement="The supplier provides a GDPR Art. 28 Data Processing Agreement and maintains a transparent sub-processor list with change notification.",
        retrieval_query="GDPR Article 28 Data Processing Agreement DPA sub-processor list notification",
        iso_27001="A.5.19",
        nist_csf="GV.SC-05",
        gdpr_article="Art. 28",
        weight=2.0,
    ),
)
