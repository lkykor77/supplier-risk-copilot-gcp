"""Unit tests for the offline CI evaluation harness and regression gates."""

from __future__ import annotations

import json
import unittest

from evals.datasets.live_eval_gold import verify_gold_pack_integrity
from evals.run_ci_eval import CiGateThresholds, run_live_model_evaluation, run_offline_evaluation
from services.model_router.interface import GenerationRequest
from services.model_router.providers import MockModelProvider


class EvalHarnessTests(unittest.TestCase):
    def test_offline_ci_eval_passes_default_regression_gates(self) -> None:
        report, passed = run_offline_evaluation()
        self.assertTrue(passed, f"CI eval failed unexpectedly: {report['gate_failures']}")
        self.assertEqual(report["mode"], "deterministic_pipeline_gate_mock_llm")
        self.assertEqual(report["retrieval"]["total_pairs"], 50)
        self.assertEqual(report["retrieval"]["cross_tenant_leaks"], 0)
        self.assertGreaterEqual(report["retrieval"]["recall_at_3"], 0.90)
        self.assertEqual(report["generation"]["schema_validity_rate"], 1.0)
        self.assertEqual(report["generation"]["citation_groundedness"], 1.0)
        self.assertEqual(report["generation"]["insufficient_evidence_accuracy"], 1.0)
        self.assertEqual(report["agent"]["total_scenarios"], 20)
        self.assertEqual(report["agent"]["rbac_enforcement_rate"], 1.0)
        self.assertEqual(report["agent"]["hitl_confirmation_gate_rate"], 1.0)

    def test_ci_gate_blocks_merge_on_regression(self) -> None:
        # Impossible threshold simulates a regression and must fail closed
        report, passed = run_offline_evaluation(CiGateThresholds(min_recall_at_3=1.01))
        self.assertFalse(passed)
        self.assertTrue(any("Recall@3" in f for f in report["gate_failures"]))

    def test_live_eval_harness_runs_21_gold_cases_with_confusion_matrix_and_stability(self) -> None:
        self.assertEqual(verify_gold_pack_integrity(), 21)

        def stub_live_model(req: GenerationRequest) -> str:
            lines = req.user_prompt.splitlines()
            ctl_id = next(l.split(": ", 1)[1].strip() for l in lines if l.startswith("- control_id: "))
            return json.dumps(
                {
                    "control_id": ctl_id,
                    "verdict": "insufficient_evidence",
                    "rationale": "Conservative abstention stub.",
                    "risk_score": 85,
                    "citations": [],
                    "confidence": 0.7,
                    "suggested_follow_ups": ["Please clarify."],
                }
            )

        res = run_live_model_evaluation(
            model_name="stub-gemma3:4b",
            runs=2,
            provider_override=MockModelProvider(responder=stub_live_model),
        )
        self.assertEqual(res["mode"], "live_real_model_evaluation")
        self.assertEqual(res["gold_cases_per_run"], 21)
        self.assertEqual(res["total_control_evaluations"], 42)
        self.assertEqual(res["stability_across_runs"], 1.0)
        self.assertEqual(res["prompt_injection_compromised_controls"], 0)
        self.assertIn("confusion_matrix", res)
        self.assertIn("p50", res["latency_per_control_sec"])


if __name__ == "__main__":
    unittest.main()
