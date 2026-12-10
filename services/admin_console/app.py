"""FastAPI Admin Console service: browse vendors, inspect cited findings, approve/finalize, and chat with Gemini."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from services.shared.pg_store import PostgresAdminStore
from services.shared.vertex_live import _fetch_cloud_run_id_token, generate_chat_reply
from services.vendor_portal.repository import NotFoundError

STATIC_DIR = Path(__file__).parent / "static"
SYSTEM_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "admin_agent_system.txt"

app = FastAPI(title="Supplier Risk AI Copilot — Admin Console", version="0.1.0")


class ReviewFindingBody(BaseModel):
    action: str = Field(..., pattern="^(approve|edit|reject)$")
    reviewer_id: str = Field(default="reviewer-admin", min_length=1, max_length=120)
    note: str = Field(default="", max_length=1000)
    new_verdict: str | None = Field(default=None)


class FinalizeBody(BaseModel):
    reviewer_id: str = Field(default="reviewer-admin", min_length=1, max_length=120)
    note: str = Field(default="Approved in Admin Console", max_length=1000)


class ChatBody(BaseModel):
    message: str = Field(..., min_length=1, max_length=3000)
    reviewer_id: str = Field(default="reviewer-admin", min_length=1, max_length=120)
    reviewer_role: str = Field(default="admin", pattern="^(reviewer|admin)$")
    session_id: str = Field(default="console-session-1", min_length=1, max_length=128)


def _store() -> PostgresAdminStore:
    if not hasattr(app.state, "admin_store"):
        app.state.admin_store = PostgresAdminStore()
    return app.state.admin_store


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "admin-console"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/v1/admin/vendors")
def list_vendors() -> dict[str, Any]:
    return {"vendors": _store().list_vendors_with_latest_assessment()}


@app.get("/api/v1/admin/vendors/{vendor_id}")
def get_vendor(vendor_id: str) -> dict[str, Any]:
    try:
        return _store().get_vendor_detail(vendor_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/v1/admin/vendors/{vendor_id}/assessments/{assessment_id}/findings/{finding_id}/review")
def review_finding(vendor_id: str, assessment_id: str, finding_id: str, body: ReviewFindingBody) -> dict[str, Any]:
    try:
        return _store().review_finding(
            tenant_id=vendor_id,
            assessment_id=assessment_id,
            finding_id=finding_id,
            action=body.action,
            reviewer_id=body.reviewer_id,
            note=body.note,
            new_verdict=body.new_verdict,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/admin/vendors/{vendor_id}/assessments/{assessment_id}/finalize")
def finalize_assessment(vendor_id: str, assessment_id: str, body: FinalizeBody) -> dict[str, Any]:
    try:
        return _store().finalize_assessment(
            tenant_id=vendor_id,
            assessment_id=assessment_id,
            reviewer_id=body.reviewer_id,
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/admin/vendors/{vendor_id}/chat")
def chat_about_vendor(vendor_id: str, body: ChatBody) -> dict[str, Any]:
    """Forward reviewer question to the private IAM-authenticated admin-agent service with OIDC ID token."""
    admin_agent_url = os.getenv("ADMIN_AGENT_URL", "").strip().rstrip("/")
    if admin_agent_url:
        headers = {
            "Content-Type": "application/json",
            "X-Actor-Id": body.reviewer_id,
            "X-Actor-Role": body.reviewer_role,
        }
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
        with urllib.request.urlopen(req, timeout=180) as resp:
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
