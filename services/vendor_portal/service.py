"""Framework-agnostic Vendor Portal service enforcing tenant isolation, validation & scan hooks."""

from __future__ import annotations

import uuid
from dataclasses import asdict

from .auth import TenantContext, TokenVerifier
from .malware import HeuristicMalwareScanner, MalwareScanner
from .models import (
    UploadRequest,
    validate_submission_type,
    validate_upload_request,
)
from .repository import VendorRepository
from .storage import SignedUrlSigner


class VendorPortalService:
    """Core business logic for Vendor Portal operations.

    All methods derive `tenant_id` exclusively from the verified JWT `TenantContext`
    and never trust client-supplied tenant identifiers.
    """

    def __init__(
        self,
        repo: VendorRepository,
        verifier: TokenVerifier,
        signer: SignedUrlSigner,
        scanner: MalwareScanner | None = None,
    ) -> None:
        self._repo = repo
        self._verifier = verifier
        self._signer = signer
        self._scanner = scanner or HeuristicMalwareScanner()

    def authenticate(self, authorization_header: str | None) -> TenantContext:
        return self._verifier.verify_bearer_token(authorization_header)

    def get_workspace(self, ctx: TenantContext) -> dict:
        vendor = self._repo.get_vendor(ctx.tenant_id)
        submissions = self._repo.list_submissions(ctx.tenant_id)
        follow_ups = self._repo.list_open_approved_follow_ups(ctx.tenant_id)
        return {
            "vendor": asdict(vendor),
            "submissions": [
                {
                    **asdict(sub),
                    "documents": [asdict(d) for d in self._repo.list_documents(ctx.tenant_id, sub.id)],
                }
                for sub in submissions
            ],
            "open_follow_ups": [asdict(f) for f in follow_ups],
        }

    def create_submission(self, ctx: TenantContext, submission_type: str, notes: str = "") -> dict:
        valid_type = validate_submission_type(submission_type)
        sub = self._repo.create_submission(ctx.tenant_id, valid_type, notes=notes)
        return asdict(sub)

    def get_submission(self, ctx: TenantContext, submission_id: str) -> dict:
        sub = self._repo.get_submission(ctx.tenant_id, submission_id)
        docs = self._repo.list_documents(ctx.tenant_id, sub.id)
        return {**asdict(sub), "documents": [asdict(d) for d in docs]}

    def request_upload_url(self, ctx: TenantContext, submission_id: str, req: UploadRequest) -> dict:
        # Verify submission belongs to caller's tenant before minting any URL
        self._repo.get_submission(ctx.tenant_id, submission_id)
        validated = validate_upload_request(req)
        doc_id = str(uuid.uuid4())
        signed = self._signer.create_upload_url(
            tenant_id=ctx.tenant_id,
            submission_id=submission_id,
            doc_id=doc_id,
            upload=validated,
        )
        doc = self._repo.create_document(
            tenant_id=ctx.tenant_id,
            submission_id=submission_id,
            doc_id=doc_id,
            original_filename=validated.original_filename,
            content_type=validated.content_type,
            size_bytes=validated.size_bytes,
            gcs_uri=signed.gcs_uri,
        )
        return {
            "document": asdict(doc),
            "upload": asdict(signed),
        }

    def confirm_upload_and_scan(
        self,
        ctx: TenantContext,
        submission_id: str,
        doc_id: str,
        file_bytes: bytes,
    ) -> dict:
        """Execute malware scanning hook on uploaded payload before marking ready for ingestion."""
        doc = self._repo.get_document(ctx.tenant_id, submission_id, doc_id)
        result = self._scanner.scan_bytes(
            content=file_bytes,
            content_type=doc.content_type,
            filename=doc.original_filename,
        )
        if result.verdict == "CLEAN":
            updated = self._repo.update_document_scan(
                tenant_id=ctx.tenant_id,
                submission_id=submission_id,
                doc_id=doc_id,
                scan_status="CLEAN",
                scan_detail=f"[{result.engine}] {result.detail}",
                ingest_status="UPLOADED",
            )
            self._repo.update_submission_status(ctx.tenant_id, submission_id, "PROCESSING")
        else:
            updated = self._repo.update_document_scan(
                tenant_id=ctx.tenant_id,
                submission_id=submission_id,
                doc_id=doc_id,
                scan_status=result.verdict,
                scan_detail=f"[{result.engine}] {result.detail}",
                ingest_status="FAILED",
            )
        return {
            "document": asdict(updated),
            "scan": asdict(result),
        }

    def list_open_follow_ups(self, ctx: TenantContext) -> list[dict]:
        return [asdict(f) for f in self._repo.list_open_approved_follow_ups(ctx.tenant_id)]
