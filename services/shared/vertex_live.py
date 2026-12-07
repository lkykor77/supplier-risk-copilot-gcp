"""Live LLM adapters: Warsaw Open-Weight Cloud Run (IAM-authenticated) + Vertex AI Gemini EU."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from services.model_router.interface import GenerationRequest


def _fetch_cloud_run_id_token(audience: str) -> str:
    """Fetch an IAM OIDC ID token from the GCE/Cloud Run metadata server for private service-to-service calls."""
    url = (
        "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
        f"?audience={urllib.parse.quote(audience, safe='')}"
    )
    req = urllib.request.Request(url, headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read().decode("utf-8").strip()


class OpenWeightCloudRunProvider:
    """Calls our IAM-authenticated open-weight Ollama Cloud Run service in europe-central2 (Warsaw)."""

    def __init__(
        self,
        endpoint_url: str,
        model_name: str = "gemma3:4b",
        temperature: float = 0.0,
        max_output_tokens: int = 384,
        timeout_seconds: float = 180.0,
    ) -> None:
        self._endpoint_url = endpoint_url.rstrip("/")
        self._model_name = model_name
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._timeout_seconds = timeout_seconds

    @property
    def provider_name(self) -> str:
        return "warsaw_open_weight"

    @property
    def model_name(self) -> str:
        return self._model_name

    def _call_chat(self, system_prompt: str, user_prompt: str, json_mode: bool = True) -> tuple[str, int, int]:
        headers = {"Content-Type": "application/json"}
        if self._endpoint_url.startswith("https://"):
            try:
                token = _fetch_cloud_run_id_token(self._endpoint_url)
                headers["Authorization"] = f"Bearer {token}"
            except Exception:
                pass  # Local/unauthenticated dev fallback

        payload: dict = {
            "model": self._model_name,
            "temperature": self._temperature,
            "max_tokens": self._max_output_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        req = urllib.request.Request(
            url=f"{self._endpoint_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self._timeout_seconds) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                text = (body["choices"][0]["message"]["content"] or "").strip()
                usage = body.get("usage", {})
                return text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
            except urllib.error.HTTPError as exc:
                if exc.code in {500, 502, 503, 504} and attempt < 2:
                    last_exc = exc
                    time.sleep(4 * (attempt + 1))
                    continue
                raise
        raise last_exc or RuntimeError("OpenWeightCloudRunProvider failed after retries.")

    def generate_raw(self, request: GenerationRequest) -> tuple[str, int, int]:
        return self._call_chat(request.system_prompt, request.user_prompt, json_mode=True)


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


def build_live_assessment_provider(project_id: str) -> OpenWeightCloudRunProvider | LiveVertexGenAiProvider:
    """Prefer Warsaw Open-Weight Cloud Run when OPEN_LLM_URL is configured; else Vertex AI Gemini EU."""
    open_llm_url = os.getenv("OPEN_LLM_URL", "").strip()
    if open_llm_url:
        return OpenWeightCloudRunProvider(
            endpoint_url=open_llm_url,
            model_name=os.getenv("OPEN_LLM_MODEL", "gemma3:4b"),
        )
    return LiveVertexGenAiProvider(
        project_id=project_id,
        location=os.getenv("VERTEX_EU_REGION", "europe-west4"),
        model_name=os.getenv("VERTEX_GEMINI_MODEL", "gemini-2.5-flash"),
    )


def generate_chat_reply(
    project_id: str,
    system_prompt: str,
    user_message: str,
    context_json: str,
    location: str = "europe-west4",
    model_name: str | None = None,
) -> str:
    """Grounded chat helper: uses Warsaw Open-Weight Cloud Run if OPEN_LLM_URL is set, else Vertex AI EU."""
    prompt = (
        f"VERIFIED READ-ONLY TOOL DATA (from Cloud SQL):\n{context_json}\n\n"
        f"REVIEWER QUESTION:\n{user_message}"
    )

    open_llm_url = os.getenv("OPEN_LLM_URL", "").strip()
    if open_llm_url:
        provider = OpenWeightCloudRunProvider(
            endpoint_url=open_llm_url,
            model_name=os.getenv("OPEN_LLM_MODEL", "gemma3:4b"),
            temperature=0.1,
            max_output_tokens=640,
        )
        text, _, _ = provider._call_chat(system_prompt, prompt, json_mode=False)
        return text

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
