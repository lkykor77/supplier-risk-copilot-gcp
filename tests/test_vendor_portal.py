"""Unit tests for the Vendor Portal: tenant isolation, validation, signed URLs, and malware hook."""

from __future__ import annotations

import unittest

from services.vendor_portal.auth import AuthError, LocalDemoTokenVerifier
from services.vendor_portal.malware import EICAR_TEST_SIGNATURE, HeuristicMalwareScanner
from services.vendor_portal.models import (
    MAX_UPLOAD_BYTES,
    FollowUpQuestion,
    UploadRequest,
    ValidationError,
    Vendor,
)
from services.vendor_portal.repository import InMemoryVendorRepository, NotFoundError
from services.vendor_portal.service import VendorPortalService
from services.vendor_portal.storage import MockSignedUrlSigner

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"


class VendorPortalSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = InMemoryVendorRepository()
        self.repo.seed_vendor(Vendor(id=TENANT_A, name="NordicCloud", contact_email="ciso@nordiccloud.eu"))
        self.repo.seed_vendor(Vendor(id=TENANT_B, name="BalticPay", contact_email="sec@balticpay.eu"))

        self.verifier = LocalDemoTokenVerifier(
            {
                "token-a": {"uid": "u-a", "email": "ciso@nordiccloud.eu", "tenant_id": TENANT_A, "role": "vendor"},
                "token-b": {"uid": "u-b", "email": "sec@balticpay.eu", "tenant_id": TENANT_B, "role": "vendor"},
                "token-admin": {"uid": "u-adm", "email": "adm@corp.eu", "tenant_id": TENANT_A, "role": "admin"},
                "token-no-tenant": {"uid": "u-bad", "email": "x@x.eu", "role": "vendor"},
            }
        )
        self.svc = VendorPortalService(
            repo=self.repo,
            verifier=self.verifier,
            signer=MockSignedUrlSigner(bucket_name="raw-docs-eu-central2"),
            scanner=HeuristicMalwareScanner(),
        )
        self.ctx_a = self.svc.authenticate("Bearer token-a")
        self.ctx_b = self.svc.authenticate("Bearer token-b")

    # --- Authentication & Claims ---
    def test_auth_rejects_missing_or_wrong_role_or_missing_tenant(self) -> None:
        with self.assertRaises(AuthError):
            self.svc.authenticate(None)
        with self.assertRaises(AuthError):
            self.svc.authenticate("Bearer token-admin")
        with self.assertRaises(AuthError):
            self.svc.authenticate("Bearer token-no-tenant")

    # --- Strict Tenant Isolation (API & Storage Prefix) ---
    def test_cross_tenant_submission_and_upload_isolation(self) -> None:
        sub_a = self.svc.create_submission(self.ctx_a, "annual", "NordicCloud 2026")
        signed_a = self.svc.request_upload_url(
            self.ctx_a,
            sub_a["id"],
            UploadRequest("soc2_report.pdf", "application/pdf", 4096),
        )
        # Signed URL and GCS URI must be strictly scoped to TENANT_A prefix
        self.assertTrue(signed_a["upload"]["object_path"].startswith(f"tenants/{TENANT_A}/submissions/{sub_a['id']}/"))
        self.assertEqual(signed_a["upload"]["required_headers"]["x-goog-meta-tenant-id"], TENANT_A)

        # Tenant B cannot read Tenant A's submission, mint an upload URL for it, or confirm its document
        with self.assertRaises(NotFoundError):
            self.svc.get_submission(self.ctx_b, sub_a["id"])
        with self.assertRaises(NotFoundError):
            self.svc.request_upload_url(
                self.ctx_b,
                sub_a["id"],
                UploadRequest("inject.pdf", "application/pdf", 1024),
            )
        with self.assertRaises(NotFoundError):
            self.svc.confirm_upload_and_scan(
                self.ctx_b,
                sub_a["id"],
                signed_a["document"]["id"],
                b"%PDF-1.7 test",
            )

        # Workspace for Tenant B must show zero submissions from Tenant A
        ws_b = self.svc.get_workspace(self.ctx_b)
        self.assertEqual(ws_b["vendor"]["id"], TENANT_B)
        self.assertEqual(ws_b["submissions"], [])

    # --- Follow-Up Visibility Gate (HITL Approval Required) ---
    def test_follow_ups_only_expose_approved_and_same_tenant(self) -> None:
        sub_a = self.svc.create_submission(self.ctx_a, "annual")
        sub_b = self.svc.create_submission(self.ctx_b, "annual")

        self.repo.seed_follow_up(
            FollowUpQuestion(
                id="fu-a-approved",
                tenant_id=TENANT_A,
                submission_id=sub_a["id"],
                control_id="GDPR-Art33",
                question_text="Provide breach SLA",
                approved_for_vendor=True,
                status="OPEN",
            )
        )
        self.repo.seed_follow_up(
            FollowUpQuestion(
                id="fu-a-draft",
                tenant_id=TENANT_A,
                submission_id=sub_a["id"],
                control_id="ISO-A.8.5",
                question_text="Internal draft — must stay hidden",
                approved_for_vendor=False,
                status="OPEN",
            )
        )
        self.repo.seed_follow_up(
            FollowUpQuestion(
                id="fu-b-approved",
                tenant_id=TENANT_B,
                submission_id=sub_b["id"],
                control_id="NIST-PR.AC-1",
                question_text="Tenant B question",
                approved_for_vendor=True,
                status="OPEN",
            )
        )

        fu_a = self.svc.list_open_follow_ups(self.ctx_a)
        self.assertEqual([f["id"] for f in fu_a], ["fu-a-approved"])

        fu_b = self.svc.list_open_follow_ups(self.ctx_b)
        self.assertEqual([f["id"] for f in fu_b], ["fu-b-approved"])

    # --- Input Validation ---
    def test_upload_validation_blocks_bad_type_oversize_and_path_traversal(self) -> None:
        sub_a = self.svc.create_submission(self.ctx_a, "incident_update")

        # Disallowed extension
        with self.assertRaises(ValidationError):
            self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("malware.exe", "application/octet-stream", 100))

        # Extension / MIME mismatch
        with self.assertRaises(ValidationError):
            self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("policy.pdf", "application/json", 100))

        # Oversized > 25 MB
        with self.assertRaises(ValidationError):
            self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("huge.pdf", "application/pdf", MAX_UPLOAD_BYTES + 1))

        # Path traversal attempt
        with self.assertRaises(ValidationError):
            self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("../../other-tenant/secret.pdf", "application/pdf", 512))

    # --- Malware Scanning Hook ---
    def test_malware_hook_accepts_clean_pdf_and_quarantines_eicar_or_scripted_pdf(self) -> None:
        sub_a = self.svc.create_submission(self.ctx_a, "annual")

        # 1. Clean PDF passes
        clean_req = self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("clean.pdf", "application/pdf", 128))
        res_clean = self.svc.confirm_upload_and_scan(
            self.ctx_a, sub_a["id"], clean_req["document"]["id"], b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"
        )
        self.assertEqual(res_clean["scan"]["verdict"], "CLEAN")
        self.assertEqual(res_clean["document"]["scan_status"], "CLEAN")
        self.assertEqual(res_clean["document"]["ingest_status"], "UPLOADED")

        # 2. EICAR signature quarantined
        eicar_req = self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("eicar.pdf", "application/pdf", 128))
        res_eicar = self.svc.confirm_upload_and_scan(
            self.ctx_a, sub_a["id"], eicar_req["document"]["id"], b"%PDF-1.7\n" + EICAR_TEST_SIGNATURE
        )
        self.assertEqual(res_eicar["scan"]["verdict"], "QUARANTINED")
        self.assertEqual(res_eicar["document"]["ingest_status"], "FAILED")

        # 3. Embedded PDF /JavaScript quarantined
        js_req = self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("active.pdf", "application/pdf", 128))
        res_js = self.svc.confirm_upload_and_scan(
            self.ctx_a, sub_a["id"], js_req["document"]["id"], b"%PDF-1.7\n/OpenAction << /S /JavaScript >>"
        )
        self.assertEqual(res_js["scan"]["verdict"], "QUARANTINED")
        self.assertEqual(res_js["document"]["ingest_status"], "FAILED")

        # 4. Harmless /OpenAction (e.g. initial page zoom) is flagged for review, NOT quarantined
        oa_req = self.svc.request_upload_url(self.ctx_a, sub_a["id"], UploadRequest("nav.pdf", "application/pdf", 128))
        res_oa = self.svc.confirm_upload_and_scan(
            self.ctx_a, sub_a["id"], oa_req["document"]["id"], b"%PDF-1.7\n/OpenAction [3 0 R /Fit]"
        )
        self.assertEqual(res_oa["scan"]["verdict"], "CLEAN")
        self.assertIn("flagged", res_oa["scan"]["detail"].lower())


if __name__ == "__main__":
    unittest.main()
