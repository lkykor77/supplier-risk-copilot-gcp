"""Internal-only Cloud Run FastAPI entrypoint hosting the Google ADK Admin Agent."""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .agent import build_adk_admin_agent
from .tools import AdminAccessContext, AdminReadOnlyDataPlane

app = FastAPI(title="Supplier Risk AI Copilot — ADK Admin Agent", version="0.1.0")


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    message: str = Field(..., min_length=1, max_length=4000)


def _assert_eu_vertex_config() -> None:
    loc = os.getenv("GOOGLE_CLOUD_LOCATION", "europe-west4")
    if not loc.startswith("europe-"):
        raise RuntimeError(f"EU residency violation: GOOGLE_CLOUD_LOCATION must be europe-*, got '{loc}'.")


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
    """Run one turn of the Google ADK Runner scoped to the caller's RBAC context."""
    _assert_eu_vertex_config()
    ctx = _extract_admin_context(x_actor_id, x_actor_role, x_allowed_vendors)

    from google.adk.runners import Runner  # type: ignore[import-not-found]
    from google.adk.sessions import InMemorySessionService  # type: ignore[import-not-found]
    from google.genai import types  # type: ignore[import-not-found]

    # Production wires Cloud SQL read-only data plane (`adk_readonly_role`) + DatabaseSessionService
    data_plane: AdminReadOnlyDataPlane = app.state.data_plane
    agent = build_adk_admin_agent(data_plane=data_plane, ctx=ctx)

    session_service = getattr(app.state, "session_service", None) or InMemorySessionService()
    app.state.session_service = session_service

    runner = Runner(agent=agent, app_name="supplier_risk_admin", session_service=session_service)
    content = types.Content(role="user", parts=[types.Part.from_text(text=body.message)])

    final_text = ""
    async for event in runner.run_async(
        user_id=ctx.actor_id, session_id=body.session_id, new_message=content
    ):
        if event.is_final_response() and event.content and event.content.parts:
            final_text = "".join(p.text or "" for p in event.content.parts)

    return {
        "session_id": body.session_id,
        "actor_id": ctx.actor_id,
        "response": final_text,
    }
