"""Unit tests for the offline CI evaluation harness and regression gates."""

from __future__ import annotations

import unittest

from evals.run_ci_eval import CiGateThresholds, run_offline_evaluation


class EvalHarnessTests(unittest.TestCase):
    def test_offline_ci_eval_passes_default_regression_gates(self) -> None:
        report, passed = run_offline_evaluation()
        self.assertTrue(passed, f"CI eval failed unexpectedly: {report['gate_failures']}")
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


if __name__ == "__main__":
    unittest.main()
