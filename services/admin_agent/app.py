"""Private IAM-authenticated Cloud Run FastAPI service hosting the Admin Agent."""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .agent import build_adk_admin_agent
from .pg_data_plane import PostgresAdminAgentToolkit
from .runtime import run_tool_calling_agent
from .tools import AdminAccessContext, AdminAgentToolkit, AdminReadOnlyDataPlane

app = FastAPI(title="Supplier Risk AI Copilot — Admin Agent", version="0.2.0")


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    message: str = Field(..., min_length=1, max_length=4000)
    vendor_id: str | None = Field(default=None, max_length=128)


def _extract_admin_context(
    x_actor_id: str | None,
    x_actor_role: str | None,
    x_allowed_vendors: str | None,
) -> AdminAccessContext:
    """Extract verified caller context forwarded by IAM-authenticated admin-console."""
    if not x_actor_id or x_actor_role not in {"reviewer", "admin"}:
        raise HTTPException(status_code=401, detail="Missing verified reviewer/admin identity headers.")
    allowed = (
        frozenset(v.strip() for v in x_allowed_vendors.split(",") if v.strip())
        if x_allowed_vendors
        else None
    )
    return AdminAccessContext(actor_id=x_actor_id, role=x_actor_role, allowed_vendor_ids=allowed)  # type: ignore[arg-type]


def _build_toolkit(ctx: AdminAccessContext) -> Any:
    """Use real Cloud SQL SELECT-only toolkit when DB is configured; else injected test data_plane."""
    if os.getenv("CLOUD_SQL_CONNECTION_NAME") or os.getenv("ADK_DATABASE_URL") or os.getenv("DATABASE_URL"):
        return PostgresAdminAgentToolkit(ctx=ctx)
    data_plane: AdminReadOnlyDataPlane | None = getattr(app.state, "data_plane", None)
    if data_plane is None:
        raise HTTPException(status_code=503, detail="Admin Agent data plane is not configured.")
    return AdminAgentToolkit(data_plane=data_plane, ctx=ctx)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "admin-agent"}


@app.post("/api/v1/agent/chat")
async def chat_with_agent(
    body: ChatRequest,
    x_actor_id: str | None = Header(default=None),
    x_actor_role: str | None = Header(default=None),
    x_allowed_vendors: str | None = Header(default=None),
) -> dict[str, Any]:
    """Run one turn of the Admin Agent strictly scoped to the caller's verified RBAC context."""
    ctx = _extract_admin_context(x_actor_id, x_actor_role, x_allowed_vendors)
    toolkit = _build_toolkit(ctx)

    # 1. Live Free-Trial / Open-Weight path (private IAM Cloud Run Gemma 3 4B) -> real tool-calling loop
    open_llm_url = os.getenv("OPEN_LLM_URL", "").strip()
    if open_llm_url or getattr(app.state, "override_provider", None) is not None:
        provider = getattr(app.state, "override_provider", None)
        if provider is None:
            from services.shared.vertex_live import OpenWeightCloudRunProvider

            provider = OpenWeightCloudRunProvider(
                endpoint_url=open_llm_url,
                model_name=os.getenv("OPEN_LLM_MODEL", "gemma3:4b"),
                temperature=0.0,
                max_output_tokens=640,
            )
        turn = run_tool_calling_agent(
            toolkit=toolkit,
            provider=provider,
            message=body.message,
            vendor_id=body.vendor_id,
            max_steps=3,
        )
        return {
            "session_id": body.session_id,
            "actor_id": ctx.actor_id,
            "runtime": "tool_calling_agent",
            "tool_calls": turn.tool_calls,
            "response": turn.answer,
        }

    # 2. Enterprise Prod path -> native Google ADK LlmAgent + Runner on Vertex AI EU
    loc = os.getenv("GOOGLE_CLOUD_LOCATION", "europe-west4")
    if not loc.startswith("europe-"):
        raise HTTPException(status_code=500, detail=f"EU residency violation: GOOGLE_CLOUD_LOCATION='{loc}'.")

    from google.adk.runners import Runner  # type: ignore[import-not-found]
    from google.adk.sessions import InMemorySessionService  # type: ignore[import-not-found]
    from google.genai import types  # type: ignore[import-not-found]

    agent = build_adk_admin_agent(data_plane=getattr(app.state, "data_plane", None), ctx=ctx, toolkit=toolkit)
    session_service = getattr(app.state, "session_service", None) or InMemorySessionService()
    app.state.session_service = session_service

    runner = Runner(agent=agent, app_name="supplier_risk_admin", session_service=session_service)
    prompt_text = f"[Active vendor_id: {body.vendor_id}]\n{body.message}" if body.vendor_id else body.message
    content = types.Content(role="user", parts=[types.Part.from_text(text=prompt_text)])

    final_text = ""
    async for event in runner.run_async(
        user_id=ctx.actor_id, session_id=body.session_id, new_message=content
    ):
        if event.is_final_response() and event.content and event.content.parts:
            final_text = "".join(p.text or "" for p in event.content.parts)

    return {
        "session_id": body.session_id,
        "actor_id": ctx.actor_id,
        "runtime": "google_adk_vertex_eu",
        "tool_calls": [],
        "response": final_text,
    }
