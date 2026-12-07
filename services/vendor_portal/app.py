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
    use_pg = bool(os.getenv("CLOUD_SQL_CONNECTION_NAME") or os.getenv("DATABASE_URL"))

    if use_pg:
        from services.shared.pg_store import PostgresVendorRepository

        repo = PostgresVendorRepository()
    else:
        repo = InMemoryVendorRepository()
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

    if mode == "production":
        verifier = IdentityPlatformVerifier()
        signer = GcsSignedUrlSigner(
            bucket_name=os.environ["RAW_DOCS_BUCKET"],
            service_account_email=os.getenv("SIGNER_SERVICE_ACCOUNT"),
        )
    else:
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
        signer = MockSignedUrlSigner(bucket_name=os.getenv("RAW_DOCS_BUCKET", "supplier-risk-raw-docs-eu-central2"))

    return VendorPortalService(repo=repo, verifier=verifier, signer=signer, scanner=HeuristicMalwareScanner())


def _run_inline_live_assessment(
    svc: VendorPortalService,
    ctx: TenantContext,
    submission_id: str,
    doc_record: dict,
    payload: bytes,
) -> dict | None:
    """In dev live-demo mode, run real PyMuPDF + SDP + Vertex AI Gemini EU assessment & persist to Cloud SQL."""
    if os.getenv("ENABLE_INLINE_ASSESSMENT", "false").lower() != "true":
        return None
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    if not project_id:
        return None

    from services.assessment_worker.assessor import ControlAssessor
    from services.ingestion_worker.embedder import LocalHashEmbedder
    from services.ingestion_worker.models import IndexConfig, IngestionEvent
    from services.ingestion_worker.parser import HybridDocumentParser
    from services.ingestion_worker.pipeline import IngestionPipeline
    from services.ingestion_worker.vector_store import InMemoryVersionedVectorStore
    from services.shared.pg_store import is_postgres_configured, persist_assessment_run
    from services.shared.vertex_live import LiveVertexGenAiProvider

    cfg = IndexConfig(version_tag="live-v1", chunk_size_chars=600, chunk_overlap_chars=80, embedding_model="local-hash-v1", embedding_dim=128)
    embedder = LocalHashEmbedder(dimension=128)
    store = InMemoryVersionedVectorStore()
    store.register_index_version(cfg, activate=True)

    pipeline = IngestionPipeline(parser=HybridDocumentParser(), embedder=embedder, store=store)
    pipeline.ingest(
        IngestionEvent(
            tenant_id=ctx.tenant_id,
            submission_id=submission_id,
            document_id=doc_record["id"],
            source_filename=doc_record["original_filename"],
            gcs_uri=doc_record["gcs_uri"],
            gcs_generation="live-1",
            content_type=doc_record["content_type"],
            scan_status="CLEAN",
        ),
        payload,
        cfg,
    )

    provider = LiveVertexGenAiProvider(
        project_id=project_id,
        location=os.getenv("VERTEX_EU_REGION", "europe-west4"),
        model_name=os.getenv("VERTEX_GEMINI_MODEL", "gemini-2.5-flash"),
    )
    assessor = ControlAssessor(store=store, embedder=embedder, provider=provider, min_similarity=0.05)
    run = assessor.assess_submission(ctx.tenant_id, submission_id)

    if is_postgres_configured():
        persist_assessment_run(run)

    svc._repo.update_document_scan(
        ctx.tenant_id, submission_id, doc_record["id"], "CLEAN", doc_record["scan_detail"], "INDEXED"
    )
    svc._repo.update_submission_status(ctx.tenant_id, submission_id, "UNDER_REVIEW")
    return {
        "assessment_id": run.id,
        "model": f"{run.model_provider}/{run.model_name}",
        "overall_risk_score": run.overall_risk_score,
        "findings_count": len(run.findings),
        "status": run.status,
    }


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
            result = svc.confirm_upload_and_scan(ctx, submission_id, doc_id, payload)
            if result["scan"]["verdict"] == "CLEAN":
                try:
                    assessment_summary = _run_inline_live_assessment(
                        svc, ctx, submission_id, result["document"], payload
                    )
                    if assessment_summary:
                        result["assessment"] = assessment_summary
                except Exception as exc:
                    result["assessment_error"] = str(exc)
            return result
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/follow-ups")
    def list_follow_ups(ctx: TenantContext = Depends(get_tenant_ctx)) -> dict:
        return {"open_follow_ups": svc.list_open_follow_ups(ctx)}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()
