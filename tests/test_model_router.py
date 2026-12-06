"""Unit tests for the unified Model Router: config switching, EU residency guardrails, and JSON schema retries."""

from __future__ import annotations

import json
import unittest

from services.model_router import (
    GenerationRequest,
    GkeOpenWeightProvider,
    MockModelProvider,
    ModelRouter,
    ModelServingConfig,
    SchemaValidationError,
    VertexGeminiProvider,
    VertexModelGardenProvider,
    build_provider_from_config,
)


class ModelRouterTests(unittest.TestCase):
    def test_config_switches_backends_cleanly(self) -> None:
        gemini_cfg = ModelServingConfig(backend="vertex_gemini", project_id="demo-proj", location="europe-west4")
        self.assertIsInstance(build_provider_from_config(gemini_cfg), VertexGeminiProvider)

        gke_vllm_cfg = ModelServingConfig(
            backend="gke_vllm", model_name="google/gemma-2-9b-it", endpoint_url="http://10.128.0.20:8000"
        )
        p_vllm = build_provider_from_config(gke_vllm_cfg)
        self.assertIsInstance(p_vllm, GkeOpenWeightProvider)
        self.assertEqual(p_vllm.provider_name, "gke_vllm")

        gke_cpu_cfg = ModelServingConfig(
            backend="gke_cpu_ollama", model_name="gemma2:2b", endpoint_url="http://10.128.0.15:11434"
        )
        p_cpu = build_provider_from_config(gke_cpu_cfg)
        self.assertIsInstance(p_cpu, GkeOpenWeightProvider)
        self.assertEqual(p_cpu.provider_name, "gke_cpu_ollama")

        mg_cfg = ModelServingConfig(
            backend="vertex_model_garden",
            project_id="demo-proj",
            location="europe-west4",
            vertex_endpoint_id="projects/demo-proj/locations/europe-west4/endpoints/123",
        )
        self.assertIsInstance(build_provider_from_config(mg_cfg), VertexModelGardenProvider)

        mock_cfg = ModelServingConfig(backend="mock")
        self.assertIsInstance(build_provider_from_config(mock_cfg), MockModelProvider)

    def test_eu_residency_guardrail_rejects_non_eu_vertex_region(self) -> None:
        bad_cfg = ModelServingConfig(backend="vertex_gemini", project_id="demo-proj", location="us-central1")
        with self.assertRaises(ValueError):
            build_provider_from_config(bad_cfg)

        bad_mg = ModelServingConfig(
            backend="vertex_model_garden",
            project_id="demo-proj",
            location="us-east1",
            vertex_endpoint_id="ep-1",
        )
        with self.assertRaises(ValueError):
            build_provider_from_config(bad_mg)

    def test_router_repairs_malformed_json_on_retry_and_tracks_telemetry(self) -> None:
        attempts = {"count": 0}

        def flaky_responder(req: GenerationRequest) -> str:
            attempts["count"] += 1
            if attempts["count"] == 1:
                return "Here is my assessment: NOT VALID JSON"
            return "```json\n" + json.dumps({"verdict": "PASS", "citations": [{"page": 2}]}) + "\n```"

        router = ModelRouter(MockModelProvider(responder=flaky_responder), max_schema_retries=2)
        res = router.generate_structured(
            GenerationRequest(
                system_prompt="Assess control.",
                user_prompt="Evidence...",
                required_json_keys=("verdict", "citations"),
            )
        )
        self.assertEqual(res.retries_used, 1)
        self.assertEqual(res.parsed_json["verdict"], "PASS")
        self.assertEqual(res.provider, "mock")

    def test_router_fails_closed_when_required_keys_missing_after_retries(self) -> None:
        provider = MockModelProvider(responder=lambda req: json.dumps({"verdict": "PASS"}))
        router = ModelRouter(provider, max_schema_retries=1)
        with self.assertRaises(SchemaValidationError):
            router.generate_structured(
                GenerationRequest(
                    system_prompt="Assess control.",
                    user_prompt="Evidence...",
                    required_json_keys=("verdict", "citations"),
                )
            )


if __name__ == "__main__":
    unittest.main()
