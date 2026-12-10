"""Google Agent Development Kit (ADK) Agent definition for the Supplier Risk Admin Assistant."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .tools import AdminAccessContext, AdminAgentToolkit, AdminReadOnlyDataPlane

SYSTEM_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "admin_agent_system.txt"


def load_admin_agent_instruction() -> str:
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()


def build_adk_admin_agent(
    data_plane: AdminReadOnlyDataPlane | None,
    ctx: AdminAccessContext,
    model_name: str | None = None,
    toolkit: Any = None,
) -> Any:
    """Construct a Google ADK LlmAgent with the 5 RBAC-bound tools.

    EU Residency: In Cloud Run, set GOOGLE_GENAI_USE_VERTEXAI=TRUE and
    GOOGLE_CLOUD_LOCATION=europe-west4 so all Gemini calls stay inside the EU.
    """
    from google.adk.agents import LlmAgent  # type: ignore[import-not-found]

    tk = toolkit or AdminAgentToolkit(data_plane=data_plane, ctx=ctx)  # type: ignore[arg-type]
    selected_model = model_name or os.getenv("ADK_MODEL", "gemini-2.5-flash")

    return LlmAgent(
        name="supplier_risk_admin_agent",
        model=selected_model,
        description=(
            "Read-only + suggestion-only Third-Party Risk Management assistant that looks up "
            "vendor evidence, control findings, document pages, open follow-ups, and drafts "
            "human-confirmed follow-up emails."
        ),
        instruction=load_admin_agent_instruction(),
        tools=[
            tk.search_vendor_documents,
            tk.get_vendor_findings,
            tk.get_document_page,
            tk.list_open_followups,
            tk.draft_followup_email,
        ],
    )
