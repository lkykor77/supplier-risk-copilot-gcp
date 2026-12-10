"""FastAPI Admin Console service with server-side reviewer authentication (IAP / Identity Platform / Demo)."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from services.shared.pg_store import PostgresAdminStore
from services.shared.vertex_live import _fetch_cloud_run_id_token, generate_chat_reply
from services.vendor_portal.repository import NotFoundError

from .auth import AdminAuthenticator, AdminAuthError, ReviewerContext, build_admin_authenticator

STATIC_DIR = Path(__file__).parent / "static"
SYSTEM_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "admin_agent_system.txt"

app = FastAPI(title="Supplier Risk AI Copilot — Admin Console", version="0.2.0")


class ReviewFindingBody(BaseModel):
    # Note: actor/reviewer identity is NEVER accepted from request bodies; always derived from verified auth token.
    action: str = Field(..., pattern="^(approve|edit|reject)$")
    note: str = Field(default="", max_length=1000)
    new_verdict: str | None = Field(default=None)


class FinalizeBody(BaseModel):
    note: str = Field(default="Approved in Admin Console", max_length=1000)


class ChatBody(BaseModel):
    message: str = Field(..., min_length=1, max_length=3000)
    session_id: str = Field(default="console-session-1", min_length=1, max_length=128)


def _store() -> PostgresAdminStore:
    if not hasattr(app.state, "admin_store"):
        app.state.admin_store = PostgresAdminStore()
    return app.state.admin_store


def _authenticator() -> AdminAuthenticator:
    if not hasattr(app.state, "authenticator"):
        app.state.authenticator = build_admin_authenticator()
    return app.state.authenticator


def get_reviewer_ctx(
    authorization: str | None = Header(default=None),
    x_goog_iap_jwt_assertion: str | None = Header(default=None),
    x_goog_authenticated_user_email: str | None = Header(default=None),
) -> ReviewerContext:
    try:
        return _authenticator().authenticate(
            authorization_header=authorization,
            iap_jwt_header=x_goog_iap_jwt_assertion,
            iap_email_header=x_goog_authenticated_user_email,
        )
    except AdminAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "admin-console"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/v1/admin/me")
def whoami(ctx: ReviewerContext = Depends(get_reviewer_ctx)) -> dict[str, Any]:
    return {
        "actor_id": ctx.actor_id,
        "email": ctx.email,
        "role": ctx.role,
        "scoped_vendors": sorted(ctx.allowed_vendor_ids) if ctx.allowed_vendor_ids is not None else None,
    }


@app.get("/api/v1/admin/vendors")
def list_vendors(ctx: ReviewerContext = Depends(get_reviewer_ctx)) -> dict[str, Any]:
    vendors = _store().list_vendors_with_latest_assessment()
    if ctx.allowed_vendor_ids is not None:
        vendors = [v for v in vendors if v["id"] in ctx.allowed_vendor_ids]
    return {"vendors": vendors, "actor_id": ctx.actor_id, "role": ctx.role}


@app.get("/api/v1/admin/vendors/{vendor_id}")
def get_vendor(vendor_id: str, ctx: ReviewerContext = Depends(get_reviewer_ctx)) -> dict[str, Any]:
    try:
        ctx.assert_vendor_access(vendor_id)
        return _store().get_vendor_detail(vendor_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/v1/admin/vendors/{vendor_id}/assessments/{assessment_id}/findings/{finding_id}/review")
def review_finding(
    vendor_id: str,
    assessment_id: str,
    finding_id: str,
    body: ReviewFindingBody,
    ctx: ReviewerContext = Depends(get_reviewer_ctx),
) -> dict[str, Any]:
    try:
        ctx.assert_vendor_access(vendor_id)
        return _store().review_finding(
            tenant_id=vendor_id,
            assessment_id=assessment_id,
            finding_id=finding_id,
            action=body.action,
            reviewer_id=ctx.actor_id,  # Server-verified identity only
            note=body.note,
            new_verdict=body.new_verdict,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/admin/vendors/{vendor_id}/assessments/{assessment_id}/finalize")
def finalize_assessment(
    vendor_id: str,
    assessment_id: str,
    body: FinalizeBody,
    ctx: ReviewerContext = Depends(get_reviewer_ctx),
) -> dict[str, Any]:
    try:
        ctx.assert_vendor_access(vendor_id)
        return _store().finalize_assessment(
            tenant_id=vendor_id,
            assessment_id=assessment_id,
            reviewer_id=ctx.actor_id,  # Server-verified identity only
            note=body.note,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/admin/vendors/{vendor_id}/chat")
def chat_about_vendor(
    vendor_id: str,
    body: ChatBody,
    ctx: ReviewerContext = Depends(get_reviewer_ctx),
) -> dict[str, Any]:
    """Forward reviewer question to the private IAM-authenticated admin-agent service with OIDC ID token."""
    try:
        ctx.assert_vendor_access(vendor_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    admin_agent_url = os.getenv("ADMIN_AGENT_URL", "").strip().rstrip("/")
    if admin_agent_url:
        headers = {
            "Content-Type": "application/json",
            "X-Actor-Id": ctx.actor_id,
            "X-Actor-Role": ctx.role,
        }
        if ctx.allowed_vendor_ids is not None:
            headers["X-Allowed-Vendors"] = ",".join(sorted(ctx.allowed_vendor_ids))
        if admin_agent_url.startswith("https://"):
            try:
                token = _fetch_cloud_run_id_token(admin_agent_url)
                headers["Authorization"] = f"Bearer {token}"
            except Exception:
                pass
        payload = json.dumps(
            {
                "session_id": body.session_id,
                "vendor_id": vendor_id,
                "message": body.message,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url=f"{admin_agent_url}/api/v1/agent/chat",
            data=payload,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=280) as resp:
            agent_res = json.loads(resp.read().decode("utf-8"))
        return {
            "vendor_id": vendor_id,
            "reply": agent_res.get("response", ""),
            "tool_calls": agent_res.get("tool_calls", []),
            "runtime": agent_res.get("runtime", "admin_agent"),
        }

    # Local offline fallback if ADMIN_AGENT_URL is unset
    try:
        detail = _store().get_vendor_detail(vendor_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    project_id = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    if not project_id:
        raise HTTPException(status_code=500, detail="GOOGLE_CLOUD_PROJECT is not configured.")

    system_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
    reply = generate_chat_reply(
        project_id=project_id,
        system_prompt=system_prompt,
        user_message=body.message,
        context_json=json.dumps(detail, indent=2),
        location=os.getenv("VERTEX_EU_REGION", "europe-west4"),
    )
    return {"vendor_id": vendor_id, "reply": reply, "tool_calls": [], "runtime": "direct_fallback"}
