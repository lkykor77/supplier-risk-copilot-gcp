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
        token_claims: dict[str, dict] = {}
        nordic_tok = os.getenv("VENDOR_DEMO_NORDIC_TOKEN", "").strip()
        baltic_tok = os.getenv("VENDOR_DEMO_BALTIC_TOKEN", "").strip()
        if nordic_tok:
            token_claims[nordic_tok] = {
                "uid": "usr-nc-1",
                "email": "ciso@nordiccloud.eu",
                "tenant_id": "11111111-1111-1111-1111-111111111111",
                "role": "vendor",
            }
        if baltic_tok:
            token_claims[baltic_tok] = {
                "uid": "usr-bp-1",
                "email": "sec@balticpay.eu",
                "tenant_id": "22222222-2222-2222-2222-222222222222",
                "role": "vendor",
            }
        # Never expose hardcoded static demo tokens on Cloud Run unless explicitly opted in.
        is_cloud_run = bool(os.getenv("K_SERVICE"))
        allow_static = os.getenv("ALLOW_STATIC_DEMO_TOKENS", "false").lower() == "true"
        if not token_claims and (not is_cloud_run or allow_static):
            token_claims = {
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
        verifier = LocalDemoTokenVerifier(token_claims)
        signer = MockSignedUrlSigner(bucket_name=os.getenv("RAW_DOCS_BUCKET", "supplier-risk-raw-docs-eu-central2"))

    return VendorPortalService(repo=repo, verifier=verifier, signer=signer, scanner=HeuristicMalwareScanner())


def _prepare_inline_assessment_session(
    app: FastAPI,
    svc: VendorPortalService,
    ctx: TenantContext,
    submission_id: str,
    doc_record: dict,
    payload: bytes,
) -> dict | None:
    """Fast (< 1s) ingest stage: parse PDF/JSON, SDP redact, chunk, and create Cloud SQL assessment shell."""
    if os.getenv("ENABLE_INLINE_ASSESSMENT", "false").lower() != "true":
        return None
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    if not project_id:
        return None

    from services.assessment_worker.assessor import PROMPT_VERSION, ControlAssessor
    from services.assessment_worker.controls import DEFAULT_CONTROLS
    from services.ingestion_worker.embedder import LocalHashEmbedder
    from services.ingestion_worker.models import IndexConfig, IngestionEvent
    from services.ingestion_worker.parser import HybridDocumentParser
    from services.ingestion_worker.pipeline import IngestionPipeline
    from services.ingestion_worker.vector_store import InMemoryVersionedVectorStore
    from services.shared.pg_store import create_assessment_shell, is_postgres_configured
    from services.shared.vertex_live import build_live_assessment_provider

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

    provider = build_live_assessment_provider(project_id=project_id)
    assessor = ControlAssessor(
        store=store,
        embedder=embedder,
        provider=provider,
        controls=DEFAULT_CONTROLS,
        min_similarity=0.05,
        max_retries=1,
    )

    if is_postgres_configured():
        assessment_id = create_assessment_shell(
            tenant_id=ctx.tenant_id,
            submission_id=submission_id,
            model_provider=provider.provider_name,
            model_name=provider.model_name,
            prompt_version=PROMPT_VERSION,
            index_version=cfg.index_version,
        )
    else:
        import uuid

        assessment_id = str(uuid.uuid4())

    if not hasattr(app.state, "assessment_sessions"):
        app.state.assessment_sessions = {}
    app.state.assessment_sessions[assessment_id] = {
        "tenant_id": ctx.tenant_id,
        "submission_id": submission_id,
        "doc_id": doc_record["id"],
        "scan_detail": doc_record["scan_detail"],
        "index_version": cfg.index_version,
        "assessor": assessor,
        "controls": DEFAULT_CONTROLS,
    }

    svc._repo.update_document_scan(
        ctx.tenant_id, submission_id, doc_record["id"], "CLEAN", doc_record["scan_detail"], "INDEXED"
    )
    return {
        "assessment_id": assessment_id,
        "model": f"{provider.provider_name}/{provider.model_name}",
        "total_controls": len(DEFAULT_CONTROLS),
        "controls": [
            {"index": i, "control_id": c.control_id, "title": c.title}
            for i, c in enumerate(DEFAULT_CONTROLS)
        ],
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
                    session_info = _prepare_inline_assessment_session(
                        app, svc, ctx, submission_id, result["document"], payload
                    )
                    if session_info:
                        result["assessment_session"] = session_info
                except Exception as exc:
                    result["assessment_error"] = str(exc)
            return result
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/submissions/{submission_id}/assessments/{assessment_id}/controls/{control_index}")
    def evaluate_single_control(
        submission_id: str,
        assessment_id: str,
        control_index: int,
        ctx: TenantContext = Depends(get_tenant_ctx),
    ) -> dict:
        """Evaluate exactly 1 control per HTTP call (~12-25s) -> zero 504 timeouts & real progress %."""
        import time

        sessions = getattr(app.state, "assessment_sessions", {})
        sess = sessions.get(assessment_id)
        if not sess or sess["tenant_id"] != ctx.tenant_id or sess["submission_id"] != submission_id:
            raise HTTPException(status_code=404, detail="Assessment session not found or expired.")

        controls = sess["controls"]
        if control_index < 0 or control_index >= len(controls):
            raise HTTPException(status_code=400, detail="Invalid control_index.")

        t0 = time.perf_counter()
        control = controls[control_index]
        finding = sess["assessor"]._assess_single_control(
            ctx.tenant_id, submission_id, control, sess["index_version"]
        )
        elapsed_sec = round(time.perf_counter() - t0, 1)

        from services.shared.pg_store import is_postgres_configured, upsert_single_control_finding

        scores = {"overall_risk_score": finding.risk_score}
        if is_postgres_configured():
            scores = upsert_single_control_finding(assessment_id, ctx.tenant_id, finding)

        is_last = control_index == len(controls) - 1
        if is_last:
            svc._repo.update_submission_status(ctx.tenant_id, submission_id, "UNDER_REVIEW")
            sessions.pop(assessment_id, None)

        return {
            "control_index": control_index,
            "completed": control_index + 1,
            "total": len(controls),
            "control_id": finding.control_id,
            "verdict": finding.verdict,
            "risk_score": finding.risk_score,
            "overall_risk_score": scores["overall_risk_score"],
            "elapsed_sec": elapsed_sec,
            "done": is_last,
        }

    @app.get("/api/v1/follow-ups")
    def list_follow_ups(ctx: TenantContext = Depends(get_tenant_ctx)) -> dict:
        return {"open_follow_ups": svc.list_open_follow_ups(ctx)}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()
