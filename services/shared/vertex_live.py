"""Live Vertex AI Gemini EU adapter using the lightweight google-genai SDK (vertexai=True)."""

from __future__ import annotations

import os

from services.model_router.interface import GenerationRequest


class LiveVertexGenAiProvider:
    """Calls Vertex AI Gemini strictly in an EU region (default europe-west4) via google-genai."""

    def __init__(
        self,
        project_id: str,
        location: str = "europe-west4",
        model_name: str = "gemini-2.5-flash",
        temperature: float = 0.0,
        max_output_tokens: int = 1024,
    ) -> None:
        if not location.startswith("europe-"):
            raise ValueError(f"EU residency violation: Vertex AI location must be europe-*, got '{location}'.")
        self._project_id = project_id
        self._location = location
        self._model_name = model_name
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens

    @property
    def provider_name(self) -> str:
        return "vertex_gemini"

    @property
    def model_name(self) -> str:
        return self._model_name

    def generate_raw(self, request: GenerationRequest) -> tuple[str, int, int]:
        from google import genai  # type: ignore[import-not-found]
        from google.genai import types  # type: ignore[import-not-found]

        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if api_key:
            client = genai.Client(api_key=api_key)
        else:
            client = genai.Client(vertexai=True, project=self._project_id, location=self._location)
        cfg = types.GenerateContentConfig(
            system_instruction=request.system_prompt,
            temperature=request.temperature if request.temperature is not None else self._temperature,
            max_output_tokens=request.max_output_tokens or self._max_output_tokens,
            response_mime_type="application/json",
        )
        resp = client.models.generate_content(
            model=self._model_name,
            contents=request.user_prompt,
            config=cfg,
        )
        text = (resp.text or "").strip()
        usage = getattr(resp, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        return text, in_tok, out_tok


def generate_chat_reply(
    project_id: str,
    system_prompt: str,
    user_message: str,
    context_json: str,
    location: str = "europe-west4",
    model_name: str | None = None,
) -> str:
    """Grounded EU Vertex AI Gemini chat helper for the Admin Console ADK assistant."""
    if not location.startswith("europe-"):
        raise ValueError(f"EU residency violation: location must be europe-*, got '{location}'.")
    from google import genai  # type: ignore[import-not-found]
    from google.genai import types  # type: ignore[import-not-found]

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        client = genai.Client(api_key=api_key)
    else:
        client = genai.Client(vertexai=True, project=project_id, location=location)
    selected_model = model_name or os.getenv("VERTEX_GEMINI_MODEL", "gemini-2.5-flash")
    prompt = (
        f"VERIFIED READ-ONLY TOOL DATA (from Cloud SQL):\n{context_json}\n\n"
        f"REVIEWER QUESTION:\n{user_message}"
    )
    resp = client.models.generate_content(
        model=selected_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.1,
            max_output_tokens=1024,
        ),
    )
    return (resp.text or "").strip()
