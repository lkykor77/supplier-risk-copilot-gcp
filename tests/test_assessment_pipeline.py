"""Unit tests for the Assessment Pipeline: citation grounding, repair retries, insufficient_evidence, scoring & HITL review."""

from __future__ import annotations

import json
import unittest

from services.assessment_worker.assessor import ControlAssessor
from services.assessment_worker.controls import SecurityControl
from services.assessment_worker.review_workflow import (
    ReviewWorkflowError,
    approve_finding,
    edit_finding,
    finalize_assessment,
    reject_finding,
)
from services.ingestion_worker.embedder import LocalHashEmbedder
from services.ingestion_worker.models import IndexConfig, IngestionEvent, ParsedPage
from services.ingestion_worker.pipeline import IngestionPipeline
from services.ingestion_worker.vector_store import InMemoryVersionedVectorStore
from services.model_router.interface import GenerationRequest
from services.model_router.providers import MockModelProvider

TENANT_A = "11111111-1111-1111-1111-111111111111"

TWO_CONTROLS = (
    SecurityControl(
        control_id="CTL-03",
        title="Admin MFA",
        requirement="All administrator accounts require MFA.",
        retrieval_query="administrator multi-factor authentication MFA hardware token",
        iso_27001="A.8.5",
        nist_csf="PR.AA-03",
        gdpr_article="Art. 32",
        weight=2.0,
    ),
    SecurityControl(
        control_id="CTL-07",
        title="GDPR DPA & Sub-Processors",
        requirement="Supplier provides a GDPR Art. 28 DPA and sub-processor list.",
        retrieval_query="GDPR Article 28 Data Processing Agreement DPA sub-processor list",
        iso_27001="A.5.19",
        nist_csf="GV.SC-05",
        gdpr_article="Art. 28",
        weight=2.0,
    ),
)


class StubParser:
    def __init__(self, pages: list[ParsedPage]) -> None:
        self._pages = pages

    def parse(self, raw_bytes: bytes, content_type: str) -> list[ParsedPage]:
        return self._pages


class AssessmentPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = IndexConfig(version_tag="v1", chunk_size_chars=400, chunk_overlap_chars=40, embedding_model="local-hash-v1", embedding_dim=64)
        self.embedder = LocalHashEmbedder(dimension=64)
        self.store = InMemoryVersionedVectorStore()
        self.store.register_index_version(self.cfg, activate=True)

        # Ingest a supplier policy that covers MFA on page 2, but has ZERO mention of GDPR DPA
        pages = [
            ParsedPage(
                page_number=2,
                extraction_method="pymupdf",
                text="2.1 Access Control\nAll administrator accounts require hardware-backed multi-factor authentication (MFA) via FIDO2 tokens.",
            )
        ]
        pipeline = IngestionPipeline(parser=StubParser(pages), embedder=self.embedder, store=self.store)
        pipeline.ingest(
            IngestionEvent(TENANT_A, "sub-1", "doc-1", "nordic_security.pdf", "gs://b/doc1", "g1", "application/pdf"),
            b"stub",
            self.cfg,
        )

    def test_citation_repair_retry_and_insufficient_evidence_short_circuit(self) -> None:
        calls = {"count": 0}

        def flaky_llm(req: GenerationRequest) -> str:
            calls["count"] += 1
            if calls["count"] == 1:
                # First attempt: forged quote & wrong page -> MUST be rejected and retried!
                return json.dumps(
                    {
                        "control_id": "CTL-03",
                        "verdict": "met",
                        "rationale": "MFA is enabled.",
                        "risk_score": 0,
                        "citations": [{"document": "nordic_security.pdf", "page": 99, "quote": "Invented quote"}],
                        "confidence": 0.9,
                        "suggested_follow_ups": [],
                    }
                )
            # Second attempt: valid verbatim citation on page 2
            return json.dumps(
                {
                    "control_id": "CTL-03",
                    "verdict": "met",
                    "rationale": "Hardware-backed FIDO2 MFA is enforced for all administrator accounts.",
                    "risk_score": 0,
                    "citations": [
                        {
                            "document": "nordic_security.pdf",
                            "page": 2,
                            "quote": "All administrator accounts require hardware-backed multi-factor authentication (MFA) via FIDO2 tokens.",
                        }
                    ],
                    "confidence": 0.95,
                    "suggested_follow_ups": [],
                }
            )

        assessor = ControlAssessor(
            store=self.store,
            embedder=self.embedder,
            provider=MockModelProvider(responder=flaky_llm),
            controls=TWO_CONTROLS,
            min_similarity=0.15,
            max_retries=2,
        )
        run = assessor.assess_submission(TENANT_A, "sub-1")
        self.assertEqual(run.status, "PENDING_REVIEW")
        self.assertEqual(len(run.findings), 2)

        f_mfa = next(f for f in run.findings if f.control_id == "CTL-03")
        f_dpa = next(f for f in run.findings if f.control_id == "CTL-07")

        # CTL-03 succeeded after 1 repair retry with verified verbatim citation
        self.assertEqual(f_mfa.verdict, "met")
        self.assertEqual(f_mfa.retries_used, 1)
        self.assertEqual(f_mfa.citations[0].page, 2)
        self.assertEqual(f_mfa.risk_score, 0.0)

        # CTL-07 short-circuited to insufficient_evidence without calling the LLM
        self.assertEqual(f_dpa.verdict, "insufficient_evidence")
        self.assertEqual(f_dpa.citations, [])
        self.assertEqual(f_dpa.risk_score, 85.0)
        self.assertTrue(len(f_dpa.suggested_follow_ups) >= 1)
        self.assertEqual(calls["count"], 2)  # Only called for CTL-03 (1 failed + 1 repaired), 0 calls for CTL-07

        # Deterministic score separates confirmed gaps (0.0) from uncertainty (42.5)
        self.assertEqual(run.confirmed_gap_score, 0.0)
        self.assertEqual(run.uncertainty_score, 42.5)
        self.assertEqual(run.overall_risk_score, 42.5)

    def test_missing_citation_fails_closed_after_exhausting_retries(self) -> None:
        # Model keeps returning "met" with empty citations -> must fail closed to insufficient_evidence
        bad_llm = MockModelProvider(
            responder=lambda req: json.dumps(
                {
                    "control_id": "CTL-03",
                    "verdict": "met",
                    "rationale": "Trust me, it is met.",
                    "risk_score": 0,
                    "citations": [],
                    "confidence": 0.9,
                    "suggested_follow_ups": [],
                }
            )
        )
        assessor = ControlAssessor(
            store=self.store,
            embedder=self.embedder,
            provider=bad_llm,
            controls=(TWO_CONTROLS[0],),
            min_similarity=0.05,
            max_retries=1,
        )
        run = assessor.assess_submission(TENANT_A, "sub-1")
        finding = run.findings[0]
        self.assertEqual(finding.verdict, "insufficient_evidence")
        self.assertEqual(finding.confidence, 0.0)
        self.assertEqual(finding.citations, [])

    def test_reviewer_workflow_approve_edit_reject_audit_log_and_finalization_gate(self) -> None:
        valid_llm = MockModelProvider(
            responder=lambda req: json.dumps(
                {
                    "control_id": "CTL-03",
                    "verdict": "met",
                    "rationale": "FIDO2 MFA enforced.",
                    "risk_score": 0,
                    "citations": [
                        {
                            "document": "nordic_security.pdf",
                            "page": 2,
                            "quote": "All administrator accounts require hardware-backed multi-factor authentication (MFA)",
                        }
                    ],
                    "confidence": 0.95,
                    "suggested_follow_ups": [],
                }
            )
        )
        assessor = ControlAssessor(
            store=self.store,
            embedder=self.embedder,
            provider=valid_llm,
            controls=TWO_CONTROLS,
            min_similarity=0.15,
        )
        run = assessor.assess_submission(TENANT_A, "sub-1")
        f_mfa, f_dpa = run.findings[0], run.findings[1]

        # Cannot finalize while findings are PENDING_REVIEW
        with self.assertRaises(ReviewWorkflowError):
            finalize_assessment(run, "reviewer-anna")

        # Approve CTL-03
        approve_finding(run, f_mfa.id, "reviewer-anna", note="Verified FIDO2 statement on p.2")

        # Reject CTL-07 first -> still blocks finalization!
        reject_finding(run, f_dpa.id, "reviewer-anna", reason="Need to confirm if DPA is in separate legal packet")
        with self.assertRaises(ReviewWorkflowError):
            finalize_assessment(run, "reviewer-anna")

        # Edit requires non-empty reviewer_note
        with self.assertRaises(ReviewWorkflowError):
            edit_finding(run, f_dpa.id, "reviewer-anna", "not_met", reviewer_note="")

        # Reviewer edits CTL-07 to not_met with custom follow-up -> score updates deterministically
        edit_finding(
            run,
            f_dpa.id,
            "reviewer-anna",
            "not_met",
            reviewer_note="Confirmed no GDPR Art. 28 DPA provided.",
            new_follow_ups=["Please sign and upload our GDPR Art. 28 DPA + sub-processor list."],
        )
        self.assertEqual(run.confirmed_gap_score, 50.0)
        self.assertEqual(run.uncertainty_score, 0.0)

        # Finalize now succeeds, releases approved follow-up, and locks assessment
        finalize_assessment(run, "reviewer-anna", note="Ready for vendor follow-up")
        self.assertEqual(run.status, "FINALIZED")
        self.assertEqual(len(run.approved_follow_ups_released), 1)
        self.assertTrue(run.approved_follow_ups_released[0]["approved_for_vendor"])

        # Audit log recorded all 4 actions immutably
        self.assertEqual(
            [e.action for e in run.audit_log],
            ["APPROVE_FINDING", "REJECT_FINDING", "EDIT_FINDING", "FINALIZE_ASSESSMENT"],
        )

        # Mutating a finalized assessment is blocked
        with self.assertRaises(ReviewWorkflowError):
            approve_finding(run, f_mfa.id, "reviewer-anna")

    def test_ai_kill_switch_bypasses_llm_for_human_only_review(self) -> None:
        def should_not_be_called(req: GenerationRequest) -> str:
            raise AssertionError("LLM must not be invoked when AI_ASSESSMENT_KILL_SWITCH is active!")

        assessor = ControlAssessor(
            store=self.store,
            embedder=self.embedder,
            provider=MockModelProvider(responder=should_not_be_called),
            controls=TWO_CONTROLS,
        )
        run = assessor.assess_submission(TENANT_A, "sub-1", kill_switch_override=True)
        self.assertEqual(run.model_provider, "human_only_kill_switch")
        self.assertEqual(len(run.findings), 2)
        self.assertTrue(all(f.verdict == "insufficient_evidence" and f.review_status == "PENDING_REVIEW" for f in run.findings))


if __name__ == "__main__":
    unittest.main()
