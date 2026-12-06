"""Concrete ModelProvider adapters: Vertex AI Gemini, GKE vLLM/Ollama, Vertex Model Garden, and Mock."""

from __future__ import annotations

import json
import urllib.request
from typing import Callable

from .interface import GenerationRequest, ModelProvider, ModelServingConfig


class VertexGeminiProvider:
    """Managed Vertex AI Gemini adapter pinned strictly to an EU region."""

    def __init__(self, config: ModelServingConfig) -> None:
        config.validate_eu_residency()
        self._config = config

    @property
    def provider_name(self) -> str:
        return "vertex_gemini"

    @property
    def model_name(self) -> str:
        return self._config.model_name

    def generate_raw(self, request: GenerationRequest) -> tuple[str, int, int]:  # pragma: no cover - live GCP
        import vertexai  # type: ignore[import-not-found]
        from vertexai.generative_models import GenerationConfig, GenerativeModel  # type: ignore[import-not-found]

        vertexai.init(project=self._config.project_id, location=self._config.location)
        model = GenerativeModel(self._config.model_name, system_instruction=request.system_prompt)
        gen_cfg = GenerationConfig(
            temperature=request.temperature if request.temperature is not None else self._config.temperature,
            max_output_tokens=request.max_output_tokens or self._config.max_output_tokens,
            response_mime_type="application/json",
        )
        resp = model.generate_content(request.user_prompt, generation_config=gen_cfg)
        usage = getattr(resp, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        return (resp.text or "").strip(), in_tok, out_tok


class GkeOpenWeightProvider:
    """OpenAI-compatible client for internal GKE vLLM (GPU) or Ollama (Free Trial CPU) endpoints."""

    def __init__(self, config: ModelServingConfig) -> None:
        if not config.endpoint_url:
            raise ValueError("GkeOpenWeightProvider requires config.endpoint_url (internal GKE ILB).")
        self._config = config

    @property
    def provider_name(self) -> str:
        return self._config.backend  # 'gke_vllm' or 'gke_cpu_ollama'

    @property
    def model_name(self) -> str:
        return self._config.model_name

    def generate_raw(self, request: GenerationRequest) -> tuple[str, int, int]:
        url = f"{self._config.endpoint_url.rstrip('/')}/v1/chat/completions"
        payload = {
            "model": self._config.model_name,
            "temperature": request.temperature if request.temperature is not None else self._config.temperature,
            "max_tokens": request.max_output_tokens or self._config.max_output_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
        }
        req = urllib.request.Request(
            url=url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self._config.timeout_seconds) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
        return text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))


class VertexModelGardenProvider:
    """Dedicated Vertex AI Model Garden Endpoint adapter (e.g. Gemma 2 9B on L4 in EU)."""

    def __init__(self, config: ModelServingConfig) -> None:
        config.validate_eu_residency()
        if not config.vertex_endpoint_id:
            raise ValueError("VertexModelGardenProvider requires config.vertex_endpoint_id.")
        self._config = config

    @property
    def provider_name(self) -> str:
        return "vertex_model_garden"

    @property
    def model_name(self) -> str:
        return self._config.model_name

    def generate_raw(self, request: GenerationRequest) -> tuple[str, int, int]:  # pragma: no cover - live GCP
        from google.cloud import aiplatform  # type: ignore[import-not-found]

        aiplatform.init(project=self._config.project_id, location=self._config.location)
        endpoint = aiplatform.Endpoint(self._config.vertex_endpoint_id)
        prompt = f"<start_of_turn>user\n{request.system_prompt}\n\n{request.user_prompt}<end_of_turn>\n<start_of_turn>model\n"
        prediction = endpoint.predict(
            instances=[
                {
                    "prompt": prompt,
                    "max_tokens": request.max_output_tokens or self._config.max_output_tokens,
                    "temperature": request.temperature if request.temperature is not None else self._config.temperature,
                }
            ]
        )
        text = str(prediction.predictions[0])
        return text.strip(), 0, 0


class MockModelProvider:
    """Deterministic offline provider for CI and unit tests."""

    def __init__(
        self,
        responder: Callable[[GenerationRequest], str] | None = None,
        model_name: str = "mock-model-v1",
    ) -> None:
        self._model_name = model_name
        self._responder = responder or (
            lambda req: json.dumps({"verdict": "PASS", "rationale": "Mock verified.", "citations": []})
        )

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model_name

    def generate_raw(self, request: GenerationRequest) -> tuple[str, int, int]:
        out = self._responder(request)
        return out, len(request.user_prompt) // 4, len(out) // 4


def build_provider_from_config(config: ModelServingConfig) -> ModelProvider:
    """Factory that switches model serving backend purely via ModelServingConfig."""
    config.validate_eu_residency()
    if config.backend == "vertex_gemini":
        return VertexGeminiProvider(config)
    if config.backend in {"gke_vllm", "gke_cpu_ollama"}:
        return GkeOpenWeightProvider(config)
    if config.backend == "vertex_model_garden":
        return VertexModelGardenProvider(config)
    if config.backend == "mock":
        return MockModelProvider(model_name=config.model_name)
    raise ValueError(f"Unsupported model backend: '{config.backend}'.")
