"""LLM-driven multi-step tool-calling runtime for the Admin Agent (works with Gemma 3 4B & Vertex AI)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from services.model_router.interface import GenerationRequest, ModelProvider

from .agent import load_admin_agent_instruction
from .tools import AccessDeniedError

TOOL_SCHEMAS_TEXT = """
AVAILABLE TOOLS (call ONLY these exact tool names with JSON args):
1. get_vendor_findings(vendor_id: str) -> latest control verdicts, risk scores, citations, and finding_ids
2. search_vendor_documents(vendor_id: str, query: str) -> semantic/keyword excerpts with source_filename and page
3. get_document_page(doc_id: str, page: int) -> full text of a specific document page
4. list_open_followups(vendor_id: str) -> open follow-up questions and whether approved_for_vendor is true
5. draft_followup_email(vendor_id: str, finding_ids: list[str]) -> drafts a follow-up email (never sends; requires human confirmation)

RESPONSE PROTOCOL — return ONLY one valid JSON object:
- To invoke a tool:
  {"action": "call_tool", "tool": "<tool_name>", "args": {<arguments>}}
- When you have enough verified tool output to answer the reviewer:
  {"action": "final_answer", "answer": "<your cited response>"}
""".strip()

ALLOWED_TOOLS = frozenset(
    {
        "get_vendor_findings",
        "search_vendor_documents",
        "get_document_page",
        "list_open_followups",
        "draft_followup_email",
    }
)


@dataclass
class AgentTurnResult:
    answer: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    steps_used: int = 0


def _parse_agent_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            text = "\n".join(lines[1:-1]).strip()
            if text.lower().startswith("json"):
                text = text[4:].strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def run_tool_calling_agent(
    toolkit: Any,
    provider: ModelProvider,
    message: str,
    vendor_id: str | None = None,
    max_steps: int = 3,
) -> AgentTurnResult:
    """Execute a real LLM-driven tool-calling loop against RBAC-checked toolkit methods."""
    system_prompt = load_admin_agent_instruction() + "\n\n" + TOOL_SCHEMAS_TEXT
    transcript: list[str] = []
    if vendor_id:
        transcript.append(f"ACTIVE SELECTED VENDOR_ID: {vendor_id}")
    transcript.append(f"REVIEWER QUESTION: {message}")

    tool_calls: list[dict[str, Any]] = []

    for step in range(1, max_steps + 1):
        prompt = "\n\n".join(transcript)
        raw, _, _ = provider.generate_raw(
            GenerationRequest(
                system_prompt=system_prompt,
                user_prompt=prompt,
                temperature=0.0,
                max_output_tokens=640,
            )
        )
        parsed = _parse_agent_json(raw)
        if not parsed:
            # Model returned plain prose directly
            return AgentTurnResult(answer=raw.strip(), tool_calls=tool_calls, steps_used=step)

        action = str(parsed.get("action", "")).strip().lower()
        if action == "final_answer" or "answer" in parsed and action != "call_tool":
            return AgentTurnResult(
                answer=str(parsed.get("answer", raw)).strip(),
                tool_calls=tool_calls,
                steps_used=step,
            )

        if action == "call_tool":
            tool_name = str(parsed.get("tool", "")).strip()
            args = parsed.get("args") or {}
            if tool_name not in ALLOWED_TOOLS or not isinstance(args, dict):
                tool_result: dict[str, Any] = {"error": f"Unknown tool '{tool_name}'."}
                status = "error"
            else:
                try:
                    fn = getattr(toolkit, tool_name)
                    tool_result = fn(**args)
                    status = "ok"
                except AccessDeniedError as exc:
                    tool_result = {"error": "ACCESS_DENIED", "detail": str(exc)}
                    status = "denied"
                except Exception as exc:
                    tool_result = {"error": type(exc).__name__, "detail": str(exc)}
                    status = "error"

            tool_calls.append({"tool": tool_name, "args": args, "status": status})
            transcript.append(
                f"TOOL CALL #{step}: {tool_name}({json.dumps(args)})\n"
                f"TOOL OUTPUT #{step}:\n{json.dumps(tool_result, ensure_ascii=False)[:3500]}\n"
                f"Now either call another tool or return {{\"action\": \"final_answer\", \"answer\": \"...\"}} citing exact sources."
            )
            continue

        return AgentTurnResult(answer=raw.strip(), tool_calls=tool_calls, steps_used=step)

    # Final synthesis turn if max_steps tool calls were exhausted
    transcript.append('Summarize your findings now as {"action": "final_answer", "answer": "..."}.')
    raw, _, _ = provider.generate_raw(
        GenerationRequest(
            system_prompt=system_prompt,
            user_prompt="\n\n".join(transcript),
            temperature=0.1,
            max_output_tokens=640,
        )
    )
    parsed = _parse_agent_json(raw)
    final_answer = str(parsed.get("answer", raw)).strip() if parsed else raw.strip()
    return AgentTurnResult(answer=final_answer, tool_calls=tool_calls, steps_used=max_steps)
