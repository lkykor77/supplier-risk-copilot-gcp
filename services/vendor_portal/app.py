"""FastAPI HTTP entrypoint for the Vendor Portal Cloud Run service."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import AuthError, IdentityPlatformVerifier, LocalDemoTokenVerifier, TenantContext
from .malware import HeuristicMalwareScanner
from .models import FollowUpQuestion, UploadRequest, ValidationError, Vendor
from .repository import InMemoryVendorRepository, NotFoundError
from .service import VendorPortalService
from .storage import GcsSignedUrlSigner, MockSignedUrlSigner

STATIC_DIR = Path(__file__).parent / "static"


class CreateSubmissionBody(BaseModel):
    submission_type: str = Field(..., pattern="^(annual|incident_update)$")
    notes: str = Field(default="", max_length=1000)


class RequestUploadUrlBody(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str
    size_bytes: int = Field(..., gt=0)


def _build_default_service() -> VendorPortalService:
    mode = os.getenv("PORTAL_MODE", "demo").lower()
    repo = InMemoryVendorRepository()

    if mode == "production":
        verifier = IdentityPlatformVerifier()
        signer = GcsSignedUrlSigner(
            bucket_name=os.environ["RAW_DOCS_BUCKET"],
            service_account_email=os.getenv("SIGNER_SERVICE_ACCOUNT"),
        )
    else:
        # Demo seed with 2 isolated vendor tenants for immediate local testing
        repo.seed_vendor(Vendor(id="11111111-1111-1111-1111-111111111111", name="NordicCloud Sp. z o.o.", contact_email="ciso@nordiccloud.eu"))
        repo.seed_vendor(Vendor(id="22222222-2222-2222-2222-222222222222", name="BalticPay S.A.", contact_email="sec@balticpay.eu"))
        sub_demo = repo.create_submission("11111111-1111-1111-1111-111111111111", "annual", "2026 Annual Security Packet")
        repo.seed_follow_up(
            FollowUpQuestion(
                id="fu-001",
                tenant_id="11111111-1111-1111-1111-111111111111",
                submission_id=sub_demo.id,
                control_id="GDPR-Art33",
                question_text="Please provide evidence of your 72-hour personal data breach notification SLA and contact escalation path.",
                priority="HIGH",
                approved_for_vendor=True,
                status="OPEN",
            )
        )
        repo.seed_follow_up(
            FollowUpQuestion(
                id="fu-draft-hidden",
                tenant_id="11111111-1111-1111-1111-111111111111",
                submission_id=sub_demo.id,
                control_id="ISO-A.8.5",
                question_text="[INTERNAL DRAFT - MUST NOT BE VISIBLE TO VENDOR]",
                priority="MEDIUM",
                approved_for_vendor=False,
                status="OPEN",
            )
        )
        verifier = LocalDemoTokenVerifier(
            {
                "demo-nordiccloud-token": {
                    "uid": "usr-nc-1",
                    "email": "ciso@nordiccloud.eu",
                    "tenant_id": "11111111-1111-1111-1111-111111111111",
                    "role": "vendor",
                },
                "demo-balticpay-token": {
                    "uid": "usr-bp-1",
                    "email": "sec@balticpay.eu",
                    "tenant_id": "22222222-2222-2222-2222-222222222222",
                    "role": "vendor",
                },
            }
        )
        signer = MockSignedUrlSigner()

    return VendorPortalService(repo=repo, verifier=verifier, signer=signer, scanner=HeuristicMalwareScanner())


def create_app(service: VendorPortalService | None = None) -> FastAPI:
    app = FastAPI(title="Supplier Risk AI Copilot — Vendor Portal", version="0.1.0")
    svc = service or _build_default_service()

    def get_tenant_ctx(authorization: str | None = Header(default=None)) -> TenantContext:
        try:
            return svc.authenticate(authorization)
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok", "service": "vendor-portal"}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/v1/workspace")
    def get_workspace(ctx: TenantContext = Depends(get_tenant_ctx)) -> dict:
        try:
            return svc.get_workspace(ctx)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/submissions", status_code=201)
    def create_submission(body: CreateSubmissionBody, ctx: TenantContext = Depends(get_tenant_ctx)) -> dict:
        try:
            return svc.create_submission(ctx, body.submission_type, notes=body.notes)
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/submissions/{submission_id}")
    def get_submission(submission_id: str, ctx: TenantContext = Depends(get_tenant_ctx)) -> dict:
        try:
            return svc.get_submission(ctx, submission_id)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/submissions/{submission_id}/upload-url")
    def request_upload_url(
        submission_id: str,
        body: RequestUploadUrlBody,
        ctx: TenantContext = Depends(get_tenant_ctx),
    ) -> dict:
        try:
            return svc.request_upload_url(
                ctx,
                submission_id,
                UploadRequest(
                    filename=body.filename,
                    content_type=body.content_type,
                    size_bytes=body.size_bytes,
                ),
            )
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/submissions/{submission_id}/documents/{doc_id}/confirm")
    async def confirm_upload(
        submission_id: str,
        doc_id: str,
        file: UploadFile = File(...),
        ctx: TenantContext = Depends(get_tenant_ctx),
    ) -> dict:
        try:
            payload = await file.read()
            return svc.confirm_upload_and_scan(ctx, submission_id, doc_id, payload)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/follow-ups")
    def list_follow_ups(ctx: TenantContext = Depends(get_tenant_ctx)) -> dict:
        return {"open_follow_ups": svc.list_open_follow_ups(ctx)}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()
