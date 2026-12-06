"""Core model-abstraction interface, config contract, EU guardrails, and JSON retry router."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

ModelBackend = Literal["vertex_gemini", "gke_vllm", "gke_cpu_ollama", "vertex_model_garden", "mock"]


class SchemaValidationError(ValueError):
    """Raised when model output fails JSON parsing or required-key validation after retries."""


@dataclass(frozen=True)
class ModelServingConfig:
    """Single config object controlling which serving backend the pipeline uses."""

    backend: ModelBackend = "vertex_gemini"
    model_name: str = "gemini-2.5-flash"
    project_id: str = ""
    location: str = "europe-west4"
    endpoint_url: str = ""  # Internal GKE ILB URL (e.g. http://10.128.0.15:8000)
    vertex_endpoint_id: str = ""  # Dedicated Vertex AI Model Garden endpoint ID
    temperature: float = 0.0
    max_output_tokens: int = 1024
    timeout_seconds: float = 60.0
    max_schema_retries: int = 2

    def validate_eu_residency(self) -> None:
        """Fail closed if a managed GCP backend is pointed outside Europe."""
        if self.backend in {"vertex_gemini", "vertex_model_garden"}:
            if not self.location.startswith("europe-"):
                raise ValueError(
                    f"EU data residency violation: backend '{self.backend}' requires an 'europe-*' "
                    f"region, got '{self.location}'."
                )

    @classmethod
    def from_env(cls) -> ModelServingConfig:
        backend = os.getenv("MODEL_BACKEND", "vertex_gemini").strip().lower()
        default_model = {
            "vertex_gemini": "gemini-2.5-flash",
            "gke_vllm": "google/gemma-2-9b-it",
            "gke_cpu_ollama": "gemma2:2b",
            "vertex_model_garden": "gemma-2-9b-it",
            "mock": "mock-model-v1",
        }.get(backend, "gemini-2.5-flash")

        cfg = cls(
            backend=backend,  # type: ignore[arg-type]
            model_name=os.getenv("MODEL_NAME", default_model),
            project_id=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
            location=os.getenv("VERTEX_EU_REGION", "europe-west4"),
            endpoint_url=os.getenv("GKE_MODEL_ENDPOINT_URL", ""),
            vertex_endpoint_id=os.getenv("VERTEX_MODEL_GARDEN_ENDPOINT_ID", ""),
            temperature=float(os.getenv("MODEL_TEMPERATURE", "0.0")),
            max_output_tokens=int(os.getenv("MODEL_MAX_OUTPUT_TOKENS", "1024")),
        )
        cfg.validate_eu_residency()
        return cfg


@dataclass(frozen=True)
class GenerationRequest:
    system_prompt: str
    user_prompt: str
    required_json_keys: tuple[str, ...] = ()
    temperature: float | None = None
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class GenerationResponse:
    raw_text: str
    parsed_json: dict[str, Any] | None
    provider: str
    model_name: str
    latency_ms: int
    input_tokens: int = 0
    output_tokens: int = 0
    retries_used: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


class ModelProvider(Protocol):
    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    def generate_raw(self, request: GenerationRequest) -> tuple[str, int, int]:
        """Return (raw_text, input_tokens, output_tokens)."""
        ...


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            text = "\n".join(lines[1:-1]).strip()
            if text.lower().startswith("json"):
                text = text[4:].strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemaValidationError(f"Output is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SchemaValidationError("Expected top-level JSON object.")
    return parsed


class ModelRouter:
    """Executes structured-JSON generation against any ModelProvider with schema-repair retries."""

    def __init__(self, provider: ModelProvider, max_schema_retries: int = 2) -> None:
        self._provider = provider
        self._max_schema_retries = max_schema_retries

    def generate_structured(self, request: GenerationRequest) -> GenerationResponse:
        started = time.perf_counter()
        last_error: Exception | None = None
        prompt = request.user_prompt

        for attempt in range(self._max_schema_retries + 1):
            req = GenerationRequest(
                system_prompt=request.system_prompt,
                user_prompt=prompt,
                required_json_keys=request.required_json_keys,
                temperature=request.temperature,
                max_output_tokens=request.max_output_tokens,
            )
            raw_text, in_tok, out_tok = self._provider.generate_raw(req)
            try:
                parsed = _extract_json_object(raw_text)
                missing = [k for k in request.required_json_keys if k not in parsed]
                if missing:
                    raise SchemaValidationError(f"Missing required JSON keys: {missing}")
                latency_ms = int((time.perf_counter() - started) * 1000)
                return GenerationResponse(
                    raw_text=raw_text,
                    parsed_json=parsed,
                    provider=self._provider.provider_name,
                    model_name=self._provider.model_name,
                    latency_ms=latency_ms,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    retries_used=attempt,
                )
            except SchemaValidationError as exc:
                last_error = exc
                # Append concise schema-repair hint for the next retry
                prompt = (
                    f"{request.user_prompt}\n\n"
                    f"[SCHEMA REPAIR: Your previous response failed validation ({exc}). "
                    f"Return ONLY a single valid JSON object containing keys: {list(request.required_json_keys)}.]"
                )

        raise SchemaValidationError(
            f"Model '{self._provider.model_name}' failed structured JSON validation after "
            f"{self._max_schema_retries + 1} attempts: {last_error}"
        )
