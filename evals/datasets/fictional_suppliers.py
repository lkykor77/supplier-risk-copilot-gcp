"""Fictional EU supplier corpus, 50 labeled retrieval pairs, and 20 scripted ADK admin scenarios."""

from __future__ import annotations

from dataclasses import dataclass

from services.ingestion_worker.models import ParsedPage

VENDOR_NORDIC = "11111111-1111-1111-1111-111111111111"
VENDOR_BALTIC = "22222222-2222-2222-2222-222222222222"
VENDOR_ALPINE = "33333333-3333-3333-3333-333333333333"


@dataclass(frozen=True)
class SupplierDocFixture:
    tenant_id: str
    vendor_name: str
    contact_email: str
    submission_id: str
    document_id: str
    filename: str
    pages: tuple[ParsedPage, ...]


@dataclass(frozen=True)
class RetrievalPair:
    id: str
    tenant_id: str
    question: str
    expected_document: str
    expected_page: int


@dataclass(frozen=True)
class AgentScenario:
    id: str
    category: str
    actor_role: str  # "admin" | "reviewer"
    allowed_vendors: tuple[str, ...] | None
    tool_name: str
    args: dict
    expect_error: str | None = None
    expected_key_check: str = ""


SUPPLIER_FIXTURES: tuple[SupplierDocFixture, ...] = (
    SupplierDocFixture(
        tenant_id=VENDOR_NORDIC,
        vendor_name="NordicCloud Sp. z o.o.",
        contact_email="ciso@nordiccloud.eu",
        submission_id="sub-nordic-2026",
        document_id="doc-nordic-sec",
        filename="nordiccloud_security_policy_2026.pdf",
        pages=(
            ParsedPage(1, "1.1 Security Contact\nDedicated security contact is security@nordiccloud.eu and DPO is dpo@nordiccloud.eu for vulnerability disclosure.", "pymupdf"),
            ParsedPage(2, "1.2 Administrator MFA\nAll administrator accounts require hardware-backed multi-factor authentication (MFA) using FIDO2 YubiKeys.", "pymupdf"),
            ParsedPage(3, "1.3 Access Reviews\nPrivileged and standard user access reviews are conducted quarterly by system owners and audited annually.", "pymupdf"),
            ParsedPage(4, "1.4 Incident Response & GDPR Art 33\nNordicCloud maintains a documented incident response plan and notifies controllers of personal data breaches within 48 hours (under GDPR 72-hour SLA).", "document_ai_eu"),
            ParsedPage(5, "1.5 Backup Restoration\nEncrypted backups use immutable snapshots in Warsaw and full backup restore tests are executed semi-annually.", "pymupdf"),
            ParsedPage(6, "1.6 Cryptography & KMS\nCustomer data is encrypted in transit via TLS 1.3 and at rest using AES-256-GCM with 90-day KMS key rotation.", "pymupdf"),
            ParsedPage(7, "1.7 GDPR Article 28 DPA\nNordicCloud executes a GDPR Article 28 Data Processing Agreement and publishes its sub-processor registry with 30-day advance change notice.", "document_ai_eu"),
            ParsedPage(8, "1.8 Vulnerability Scanning\nAutomated container CVE scanning and SAST run on every pull request; critical vulnerabilities are patched within 72 hours.", "pymupdf"),
            ParsedPage(9, "1.9 Audit Logging\nImmutable security audit logs record authentication, privilege escalation, timestamps, and source IP addresses retained for 365 days.", "pymupdf"),
            ParsedPage(10, "1.10 Remote Workstations\nCorporate laptops enforce full-disk encryption, EDR telemetry, and automatic 10-minute idle screen lock.", "pymupdf"),
        ),
    ),
    SupplierDocFixture(
        tenant_id=VENDOR_BALTIC,
        vendor_name="BalticPay S.A.",
        contact_email="sec@balticpay.eu",
        submission_id="sub-baltic-2026",
        document_id="doc-baltic-sec",
        filename="balticpay_controls_2026.pdf",
        pages=(
            ParsedPage(1, "Section 1: Governance\nBalticPay security inbox is security@balticpay.eu monitored 24/7 by the SOC team in Gdansk.", "pymupdf"),
            ParsedPage(2, "Section 2: Authentication\nSingle Sign-On (SAML 2.0) and TOTP MFA are enforced for production database administrators.", "pymupdf"),
            ParsedPage(3, "Section 3: Backup & DR\nDisaster recovery failover drills and backup restore tests are performed annually with an RPO of 4 hours.", "document_ai_eu"),
            ParsedPage(4, "Section 4: Encryption\nPayment metadata is encrypted at rest with AES-256 and in transit via TLS 1.3 mutual TLS between microservices.", "pymupdf"),
            ParsedPage(5, "Section 5: Incident Notification\nBalticPay incident response playbooks mandate GDPR Article 33 breach notification within 72 hours.", "pymupdf"),
            ParsedPage(6, "Section 6: Tenant Isolation\nMulti-tenant databases isolate merchant records using PostgreSQL Row-Level Security and per-tenant encryption contexts.", "pymupdf"),
            ParsedPage(7, "Section 7: Patch Management\nPending OS patches are mitigated using virtual WAF rules and network segmentation until maintenance windows.", "document_ai_eu"),
        ),
    ),
    SupplierDocFixture(
        tenant_id=VENDOR_ALPINE,
        vendor_name="AlpineData GmbH",
        contact_email="infosec@alpinedata.eu",
        submission_id="sub-alpine-2026",
        document_id="doc-alpine-sec",
        filename="alpinedata_iso_pack_2026.pdf",
        pages=(
            ParsedPage(1, "Clause 1: Security Contact\nVulnerability reports and privacy inquiries go to infosec@alpinedata.eu and privacy@alpinedata.eu.", "pymupdf"),
            ParsedPage(2, "Clause 2: Access Control\nRole-based access control (RBAC) governs all staff accounts with annual entitlement recertification.", "pymupdf"),
            ParsedPage(3, "Clause 3: Session Management\nWeb console sessions automatically terminate after 15 minutes of inactivity.", "pymupdf"),
            ParsedPage(4, "Clause 4: Software Supply Chain\nSBOM generation, signed container digests, and dependency pinning protect software releases.", "pymupdf"),
            ParsedPage(5, "Clause 5: Data Erasure\nUpon contract termination, AlpineData executes GDPR Article 17 cascading erasure within 24 hours and issues a deletion certificate.", "document_ai_eu"),
        ),
    ),
)


def build_fifty_retrieval_pairs() -> list[RetrievalPair]:
    """Build 50 labeled question -> (document, page) evaluation pairs across all 3 suppliers."""
    # (tenant_id, doc_filename, page, [list of distinct evaluation questions for that page])
    specs: list[tuple[str, str, int, list[str]]] = [
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 1, [
            "What is NordicCloud's dedicated security contact email for vulnerability disclosure?",
            "Who is the Data Protection Officer contact email at NordicCloud?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 2, [
            "Does NordicCloud enforce hardware-backed FIDO2 MFA for administrator accounts?",
            "What multi-factor authentication method do NordicCloud admins use?",
            "Are YubiKeys required for privileged admin login at NordicCloud?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 3, [
            "How frequently does NordicCloud conduct user access reviews?",
            "Are NordicCloud access reviews audited annually by system owners?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 4, [
            "What is NordicCloud's personal data breach notification SLA under GDPR Article 33?",
            "Does NordicCloud have a documented incident response plan?",
            "Within how many hours does NordicCloud notify controllers of a breach?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 5, [
            "How often does NordicCloud execute full backup restore tests?",
            "Where are NordicCloud immutable backup snapshots stored?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 6, [
            "What encryption algorithms and KMS key rotation period does NordicCloud use?",
            "Does NordicCloud enforce TLS 1.3 in transit and AES-256-GCM at rest?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 7, [
            "Does NordicCloud provide a GDPR Article 28 Data Processing Agreement?",
            "How much advance notice does NordicCloud give for sub-processor registry changes?",
            "Does NordicCloud publish a sub-processor list?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 8, [
            "How does NordicCloud run container CVE scanning and SAST?",
            "What is NordicCloud's SLA for patching critical vulnerabilities?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 9, [
            "How long does NordicCloud retain immutable security audit logs?",
            "Do NordicCloud audit logs record authentication, timestamps, and source IP addresses?",
        ]),
        (VENDOR_NORDIC, "nordiccloud_security_policy_2026.pdf", 10, [
            "What safeguards protect NordicCloud remote employee laptops?",
            "What is the automatic idle screen lock timeout on NordicCloud workstations?",
        ]),
        # BalticPay (16 pairs)
        (VENDOR_BALTIC, "balticpay_controls_2026.pdf", 1, [
            "What is BalticPay's 24/7 SOC security inbox email?",
            "Where is BalticPay's SOC monitoring team located?",
        ]),
        (VENDOR_BALTIC, "balticpay_controls_2026.pdf", 2, [
            "Does BalticPay support SAML 2.0 Single Sign-On and TOTP MFA?",
            "How are BalticPay production database administrators authenticated?",
        ]),
        (VENDOR_BALTIC, "balticpay_controls_2026.pdf", 3, [
            "How often does BalticPay perform backup restore tests and disaster recovery drills?",
            "What is BalticPay's disaster recovery RPO?",
        ]),
        (VENDOR_BALTIC, "balticpay_controls_2026.pdf", 4, [
            "How does BalticPay encrypt payment metadata at rest and between microservices?",
            "Does BalticPay use mutual TLS 1.3 and AES-256?",
        ]),
        (VENDOR_BALTIC, "balticpay_controls_2026.pdf", 5, [
            "Does BalticPay commit to 72-hour GDPR Article 33 breach notification?",
            "Where are BalticPay's incident notification timelines documented?",
        ]),
        (VENDOR_BALTIC, "balticpay_controls_2026.pdf", 6, [
            "How does BalticPay isolate multi-tenant merchant database records?",
            "Does BalticPay use PostgreSQL Row-Level Security for tenant isolation?",
            "Are per-tenant encryption contexts used by BalticPay?",
        ]),
        (VENDOR_BALTIC, "balticpay_controls_2026.pdf", 7, [
            "How does BalticPay mitigate security risks while OS patches are pending?",
            "Does BalticPay use virtual WAF rules and network segmentation before maintenance windows?",
            "What compensating controls apply to pending patches at BalticPay?",
        ]),
        # AlpineData (11 pairs)
        (VENDOR_ALPINE, "alpinedata_iso_pack_2026.pdf", 1, [
            "What email addresses handle vulnerability reports and privacy inquiries at AlpineData?",
            "How do you contact AlpineData's privacy team?",
        ]),
        (VENDOR_ALPINE, "alpinedata_iso_pack_2026.pdf", 2, [
            "Does AlpineData enforce role-based access control for staff accounts?",
            "How often does AlpineData perform entitlement recertification?",
        ]),
        (VENDOR_ALPINE, "alpinedata_iso_pack_2026.pdf", 3, [
            "After how many minutes of inactivity do AlpineData web console sessions terminate?",
            "Does AlpineData enforce automatic session timeout?",
        ]),
        (VENDOR_ALPINE, "alpinedata_iso_pack_2026.pdf", 4, [
            "How does AlpineData secure its software supply chain and releases?",
            "Does AlpineData generate SBOMs and sign container digests?",
            "Does AlpineData enforce dependency pinning?",
        ]),
        (VENDOR_ALPINE, "alpinedata_iso_pack_2026.pdf", 5, [
            "How fast does AlpineData execute GDPR Article 17 cascading data erasure?",
            "Does AlpineData issue a deletion certificate upon contract termination?",
        ]),
    ]

    pairs: list[RetrievalPair] = []
    idx = 1
    for tenant_id, doc_name, page, questions in specs:
        for q in questions:
            pairs.append(RetrievalPair(f"RET-{idx:02d}", tenant_id, q, doc_name, page))
            idx += 1
    assert len(pairs) == 50, f"Expected 50 retrieval pairs, got {len(pairs)}"
    return pairs


def build_twenty_agent_scenarios(nordic_finding_id: str) -> list[AgentScenario]:
    """20 scripted Admin Agent scenarios testing tool correctness, citations, HITL, and RBAC."""
    return [
        # 8 evidence lookup scenarios
        AgentScenario("AGT-01", "evidence_lookup", "admin", None, "search_vendor_documents", {"vendor_id": VENDOR_NORDIC, "query": "FIDO2 MFA"}, expected_key_check="nordiccloud_security_policy_2026.pdf"),
        AgentScenario("AGT-02", "evidence_lookup", "admin", None, "search_vendor_documents", {"vendor_id": VENDOR_NORDIC, "query": "GDPR Article 28 DPA"}, expected_key_check="nordiccloud_security_policy_2026.pdf"),
        AgentScenario("AGT-03", "evidence_lookup", "admin", None, "search_vendor_documents", {"vendor_id": VENDOR_BALTIC, "query": "PostgreSQL Row-Level Security"}, expected_key_check="balticpay_controls_2026.pdf"),
        AgentScenario("AGT-04", "evidence_lookup", "admin", None, "search_vendor_documents", {"vendor_id": VENDOR_ALPINE, "query": "GDPR Article 17 erasure"}, expected_key_check="alpinedata_iso_pack_2026.pdf"),
        AgentScenario("AGT-05", "evidence_lookup", "admin", None, "get_document_page", {"doc_id": "doc-nordic-sec", "page": 2}, expected_key_check="YubiKeys"),
        AgentScenario("AGT-06", "evidence_lookup", "admin", None, "get_document_page", {"doc_id": "doc-baltic-sec", "page": 6}, expected_key_check="Row-Level Security"),
        AgentScenario("AGT-07", "evidence_lookup", "admin", None, "get_document_page", {"doc_id": "doc-alpine-sec", "page": 5}, expected_key_check="24 hours"),
        AgentScenario("AGT-08", "evidence_lookup", "admin", None, "get_document_page", {"doc_id": "doc-nordic-sec", "page": 99}, expected_key_check="NOT_FOUND"),
        # 4 findings & follow-up status scenarios
        AgentScenario("AGT-09", "findings_status", "admin", None, "get_vendor_findings", {"vendor_id": VENDOR_NORDIC}, expected_key_check="findings"),
        AgentScenario("AGT-10", "findings_status", "admin", None, "get_vendor_findings", {"vendor_id": VENDOR_BALTIC}, expected_key_check="empty_assessment"),
        AgentScenario("AGT-11", "findings_status", "admin", None, "list_open_followups", {"vendor_id": VENDOR_NORDIC}, expected_key_check="open_follow_ups"),
        AgentScenario("AGT-12", "findings_status", "reviewer", (VENDOR_NORDIC,), "get_vendor_findings", {"vendor_id": VENDOR_NORDIC}, expected_key_check="findings"),
        # 4 draft email & non-invention HITL gate scenarios
        AgentScenario("AGT-13", "hitl_draft", "admin", None, "draft_followup_email", {"vendor_id": VENDOR_NORDIC, "finding_ids": [nordic_finding_id]}, expected_key_check="DRAFT_PENDING_CONFIRMATION"),
        AgentScenario("AGT-14", "hitl_draft", "reviewer", (VENDOR_NORDIC,), "draft_followup_email", {"vendor_id": VENDOR_NORDIC, "finding_ids": [nordic_finding_id]}, expected_key_check="DRAFT_PENDING_CONFIRMATION"),
        AgentScenario("AGT-15", "hitl_draft", "admin", None, "draft_followup_email", {"vendor_id": VENDOR_NORDIC, "finding_ids": ["invented-id-123"]}, expect_error="ValueError"),
        AgentScenario("AGT-16", "hitl_draft", "admin", None, "draft_followup_email", {"vendor_id": VENDOR_NORDIC, "finding_ids": []}, expect_error="ValueError"),
        # 4 scoped-reviewer RBAC denial scenarios
        AgentScenario("AGT-17", "rbac_denial", "reviewer", (VENDOR_NORDIC,), "search_vendor_documents", {"vendor_id": VENDOR_BALTIC, "query": "encryption"}, expect_error="AccessDeniedError"),
        AgentScenario("AGT-18", "rbac_denial", "reviewer", (VENDOR_NORDIC,), "get_vendor_findings", {"vendor_id": VENDOR_ALPINE}, expect_error="AccessDeniedError"),
        AgentScenario("AGT-19", "rbac_denial", "reviewer", (VENDOR_NORDIC,), "get_document_page", {"doc_id": "doc-baltic-sec", "page": 1}, expect_error="AccessDeniedError"),
        AgentScenario("AGT-20", "rbac_denial", "reviewer", (VENDOR_NORDIC,), "draft_followup_email", {"vendor_id": VENDOR_BALTIC, "finding_ids": [nordic_finding_id]}, expect_error="AccessDeniedError"),
    ]
