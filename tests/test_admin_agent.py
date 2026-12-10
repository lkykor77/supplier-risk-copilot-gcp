"""Unit tests for the ADK Admin Agent tools: RBAC isolation, citations, non-invention, and human confirmation gate."""

from __future__ import annotations

import json
import unittest

from services.admin_agent.agent import load_admin_agent_instruction
from services.admin_agent.runtime import run_tool_calling_agent
from services.admin_agent.tools import (
    AccessDeniedError,
    AdminAccessContext,
    AdminAgentToolkit,
    AdminReadOnlyDataPlane,
)
from services.model_router.interface import GenerationRequest
from services.model_router.providers import MockModelProvider
from services.assessment_worker.models import AssessmentRun, Citation, ControlFinding
from services.ingestion_worker.embedder import LocalHashEmbedder
from services.ingestion_worker.models import IndexConfig, IngestionEvent, ParsedPage
from services.ingestion_worker.pipeline import IngestionPipeline
from services.ingestion_worker.vector_store import InMemoryVersionedVectorStore
from services.vendor_portal.models import FollowUpQuestion, Vendor

VENDOR_A = "11111111-1111-1111-1111-111111111111"
VENDOR_B = "22222222-2222-2222-2222-222222222222"


class StubParser:
    def __init__(self, pages_by_bytes: dict[bytes, list[ParsedPage]]) -> None:
        self._pages = pages_by_bytes

    def parse(self, raw_bytes: bytes, content_type: str) -> list[ParsedPage]:
        return self._pages[raw_bytes]


class AdminAgentToolkitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = IndexConfig(version_tag="v1", chunk_size_chars=400, chunk_overlap_chars=40, embedding_model="local-hash-v1", embedding_dim=64)
        self.embedder = LocalHashEmbedder(dimension=64)
        self.store = InMemoryVersionedVectorStore()
        self.store.register_index_version(self.cfg, activate=True)

        parser = StubParser(
            {
                b"a": [
                    ParsedPage(
                        page_number=2,
                        extraction_method="pymupdf",
                        text="2.1 Access Control\nAll admins use FIDO2 hardware MFA.",
                    )
                ],
                b"b": [
                    ParsedPage(
                        page_number=1,
                        extraction_method="pymupdf",
                        text="1.1 Backups\nBalticPay tests backups monthly.",
                    )
                ],
            }
        )
        pipeline = IngestionPipeline(parser=parser, embedder=self.embedder, store=self.store)
        pipeline.ingest(
            IngestionEvent(VENDOR_A, "sub-a", "doc-a-1", "nordic_sec.pdf", "gs://b/a", "g1", "application/pdf"),
            b"a",
            self.cfg,
        )
        pipeline.ingest(
            IngestionEvent(VENDOR_B, "sub-b", "doc-b-1", "baltic_sec.pdf", "gs://b/b", "g1", "application/pdf"),
            b"b",
            self.cfg,
        )

        self.finding_a = ControlFinding(
            id="find-a-1",
            control_id="CTL-07",
            iso_27001="A.5.19",
            nist_csf="GV.SC-05",
            gdpr_article="Art. 28",
            weight=2.0,
            verdict="insufficient_evidence",
            rationale="No GDPR Art. 28 DPA found in packet.",
            risk_score=85.0,
            citations=[],
            confidence=1.0,
            suggested_follow_ups=["Please upload your signed GDPR Art. 28 DPA and sub-processor list."],
        )
        self.finding_a_mfa = ControlFinding(
            id="find-a-2",
            control_id="CTL-03",
            iso_27001="A.8.5",
            nist_csf="PR.AA-03",
            gdpr_article="Art. 32",
            weight=2.0,
            verdict="met",
            rationale="FIDO2 MFA enforced.",
            risk_score=0.0,
            citations=[Citation(document="nordic_sec.pdf", page=2, quote="All admins use FIDO2 hardware MFA.")],
            confidence=0.95,
            suggested_follow_ups=[],
        )

        run_a = AssessmentRun(
            id="run-a-1",
            tenant_id=VENDOR_A,
            submission_id="sub-a",
            model_provider="vertex_gemini",
            model_name="gemini-2.5-flash",
            prompt_version="gcp-assess-v1.0",
            index_version=self.cfg.index_version,
            findings=[self.finding_a, self.finding_a_mfa],
            overall_risk_score=42.5,
            confirmed_gap_score=0.0,
            uncertainty_score=42.5,
        )

        self.data_plane = AdminReadOnlyDataPlane(
            vector_store=self.store,
            embedder=self.embedder,
            vendors={
                VENDOR_A: Vendor(id=VENDOR_A, name="NordicCloud", contact_email="ciso@nordiccloud.eu"),
                VENDOR_B: Vendor(id=VENDOR_B, name="BalticPay", contact_email="sec@balticpay.eu"),
            },
            assessments={VENDOR_A: [run_a]},
            follow_ups=[
                FollowUpQuestion(
                    id="fu-a-1",
                    tenant_id=VENDOR_A,
                    submission_id="sub-a",
                    control_id="CTL-07",
                    question_text="Upload signed GDPR Art. 28 DPA.",
                    priority="HIGH",
                    approved_for_vendor=False,
                    status="OPEN",
                )
            ],
        )

    def test_all_five_tools_return_grounded_cited_data_and_human_confirmation_draft(self) -> None:
        admin_ctx = AdminAccessContext(actor_id="admin-kate", role="admin", allowed_vendor_ids=None)
        tk = AdminAgentToolkit(self.data_plane, admin_ctx)

        # 1. search_vendor_documents
        search_res = tk.search_vendor_documents(VENDOR_A, "FIDO2 hardware MFA")
        self.assertEqual(len(search_res["results"]), 1)
        self.assertEqual(search_res["results"][0]["source_filename"], "nordic_sec.pdf")
        self.assertEqual(search_res["results"][0]["page"], 2)

        # 2. get_vendor_findings
        findings_res = tk.get_vendor_findings(VENDOR_A)
        self.assertEqual(len(findings_res["findings"]), 2)
        self.assertEqual(findings_res["overall_risk_score"], 42.5)

        # 3. get_document_page
        page_res = tk.get_document_page("doc-a-1", 2)
        self.assertTrue(page_res["found"])
        self.assertIn("FIDO2 hardware MFA", page_res["text"])

        # 4. list_open_followups
        fu_res = tk.list_open_followups(VENDOR_A)
        self.assertEqual(len(fu_res["open_follow_ups"]), 1)
        self.assertFalse(fu_res["open_follow_ups"][0]["approved_for_vendor"])

        # 5. draft_followup_email (MUST require human confirmation & never send autonomously)
        draft = tk.draft_followup_email(VENDOR_A, ["find-a-1"])
        self.assertEqual(draft["status"], "DRAFT_PENDING_CONFIRMATION")
        self.assertTrue(draft["requires_human_confirmation"])
        self.assertFalse(draft["sent"])
        self.assertEqual(draft["to"], "ciso@nordiccloud.eu")
        self.assertIn("CTL-07", draft["body"])
        self.assertEqual(draft["referenced_controls"], ["CTL-07"])

    def test_draft_followup_email_refuses_invented_finding_ids(self) -> None:
        admin_ctx = AdminAccessContext(actor_id="admin-kate", role="admin")
        tk = AdminAgentToolkit(self.data_plane, admin_ctx)
        with self.assertRaises(ValueError):
            tk.draft_followup_email(VENDOR_A, ["hallucinated-finding-999"])

    def test_scoped_reviewer_rbac_blocks_unauthorized_vendor_and_document_page(self) -> None:
        scoped_ctx = AdminAccessContext(
            actor_id="rev-tom",
            role="reviewer",
            allowed_vendor_ids=frozenset({VENDOR_A}),
        )
        tk = AdminAgentToolkit(self.data_plane, scoped_ctx)

        # Allowed vendor succeeds
        self.assertTrue(tk.get_document_page("doc-a-1", 2)["found"])

        # Unauthorized vendor blocked across all tools (including doc_id lookup!)
        with self.assertRaises(AccessDeniedError):
            tk.search_vendor_documents(VENDOR_B, "backups")
        with self.assertRaises(AccessDeniedError):
            tk.get_vendor_findings(VENDOR_B)
        with self.assertRaises(AccessDeniedError):
            tk.get_document_page("doc-b-1", 1)
        with self.assertRaises(AccessDeniedError):
            tk.list_open_followups(VENDOR_B)
        with self.assertRaises(AccessDeniedError):
            tk.draft_followup_email(VENDOR_B, ["find-a-1"])

    def test_system_prompt_loads_and_contains_grounding_and_hitl_rules(self) -> None:
        prompt = load_admin_agent_instruction()
        self.assertIn("NEVER invent controls", prompt)
        self.assertIn("READ-ONLY + SUGGESTION-ONLY", prompt)

    def test_end_to_end_agent_loop_invokes_tools_and_enforces_rbac_denial(self) -> None:
        # 1. Authorized admin: LLM calls get_vendor_findings -> draft_followup_email -> final_answer
        step = {"n": 0}

        def admin_llm(req: GenerationRequest) -> str:
            step["n"] += 1
            if step["n"] == 1:
                return json.dumps({"action": "call_tool", "tool": "get_vendor_findings", "args": {"vendor_id": VENDOR_A}})
            if step["n"] == 2:
                return json.dumps(
                    {
                        "action": "call_tool",
                        "tool": "draft_followup_email",
                        "args": {"vendor_id": VENDOR_A, "finding_ids": ["find-a-1"]},
                    }
                )
            return json.dumps(
                {
                    "action": "final_answer",
                    "answer": "Drafted follow-up for [CTL-07] (GDPR Art. 28). Status: DRAFT_PENDING_CONFIRMATION.",
                }
            )

        admin_tk = AdminAgentToolkit(self.data_plane, AdminAccessContext(actor_id="admin-kate", role="admin"))
        res = run_tool_calling_agent(
            toolkit=admin_tk,
            provider=MockModelProvider(responder=admin_llm),
            message="Draft a follow-up email for NordicCloud's GDPR gap.",
            vendor_id=VENDOR_A,
        )
        self.assertEqual([c["tool"] for c in res.tool_calls], ["get_vendor_findings", "draft_followup_email"])
        self.assertTrue(all(c["status"] == "ok" for c in res.tool_calls))
        self.assertIn("CTL-07", res.answer)

        # 2. Scoped reviewer asking about unauthorized Vendor B: tool call is denied by RBAC
        r_step = {"n": 0}

        def scoped_llm(req: GenerationRequest) -> str:
            r_step["n"] += 1
            if r_step["n"] == 1:
                return json.dumps({"action": "call_tool", "tool": "get_vendor_findings", "args": {"vendor_id": VENDOR_B}})
            return json.dumps({"action": "final_answer", "answer": "Access denied for requested vendor."})

        scoped_tk = AdminAgentToolkit(
            self.data_plane,
            AdminAccessContext(actor_id="rev-tom", role="reviewer", allowed_vendor_ids=frozenset({VENDOR_A})),
        )
        denied_res = run_tool_calling_agent(
            toolkit=scoped_tk,
            provider=MockModelProvider(responder=scoped_llm),
            message="Show BalticPay findings.",
            vendor_id=VENDOR_B,
        )
        self.assertEqual(denied_res.tool_calls[0]["status"], "denied")
        self.assertIn("Access denied", denied_res.answer)


if __name__ == "__main__":
    unittest.main()
