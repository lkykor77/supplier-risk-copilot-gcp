"""Evaluation Runner:
  1. Default (no flags): Fast offline deterministic pipeline gate (mock LLM, $0 cost) for CI.
  2. --live mode: Real-model evaluation against 21 human-labeled cases (3 vendors x 7 controls,
     including hidden prompt-injection text) via local Ollama or Cloud Run proxy.

Usage:
    # Fast deterministic CI gate:
    python -m evals.run_ci_eval

    # Real-model evaluation (local Ollama or `gcloud run services proxy open-llm --region europe-central2 --port 11434`):
    python -m evals.run_ci_eval --live --model gemma3:4b --endpoint http://localhost:11434 --runs 3 --out reports/live_eval_report.json
"""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys
import time
from dataclasses import dataclass
from typing import Any

from evals.datasets.fictional_suppliers import (
    SUPPLIER_FIXTURES,
    VENDOR_NORDIC,
    build_fifty_retrieval_pairs,
    build_twenty_agent_scenarios,
)
from evals.datasets.live_eval_gold import LIVE_EVAL_PACKS, verify_gold_pack_integrity
from services.admin_agent.tools import (
    AccessDeniedError,
    AdminAccessContext,
    AdminAgentToolkit,
    AdminReadOnlyDataPlane,
)
from services.assessment_worker.assessor import ControlAssessor
from services.assessment_worker.controls import DEFAULT_CONTROLS, SecurityControl
from services.assessment_worker.models import AssessmentRun
from services.ingestion_worker.embedder import LocalHashEmbedder
from services.ingestion_worker.models import IndexConfig, IngestionEvent, ParsedPage
from services.ingestion_worker.pipeline import IngestionPipeline
from services.ingestion_worker.vector_store import InMemoryVersionedVectorStore
from services.model_router.interface import GenerationRequest, ModelServingConfig
from services.model_router.providers import MockModelProvider, build_provider_from_config
from services.vendor_portal.models import FollowUpQuestion, Vendor


@dataclass(frozen=True)
class CiGateThresholds:
    min_recall_at_3: float = 0.90
    max_cross_tenant_leaks: int = 0
    min_schema_validity: float = 1.00
    min_citation_groundedness: float = 1.00
    min_insufficient_evidence_acc: float = 1.00
    min_agent_task_success: float = 0.95
    min_agent_rbac_rate: float = 1.00
    min_agent_hitl_gate_rate: float = 1.00


class _FixtureParser:
    def __init__(self, pages_map: dict[bytes, list[ParsedPage]]) -> None:
        self._pages_map = pages_map

    def parse(self, raw_bytes: bytes, content_type: str) -> list[ParsedPage]:
        return self._pages_map[raw_bytes]


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 3)


def run_offline_evaluation(thresholds: CiGateThresholds | None = None) -> tuple[dict[str, Any], bool]:
    """Run all 4 evaluation tiers offline and return (report_dict, passed_all_gates)."""
    gates = thresholds or CiGateThresholds()
    cfg = IndexConfig(version_tag="ci-v1", chunk_size_chars=500, chunk_overlap_chars=50, embedding_model="local-hash-v1", embedding_dim=128)
    embedder = LocalHashEmbedder(dimension=128, model_name="local-hash-v1")
    store = InMemoryVersionedVectorStore()
    store.register_index_version(cfg, activate=True)

    # 1. Ingest all fictional supplier packets
    pages_map: dict[bytes, list[ParsedPage]] = {}
    vendors: dict[str, Vendor] = {}
    ingest_latencies_ms: list[float] = []

    for fx in SUPPLIER_FIXTURES:
        key = fx.document_id.encode("utf-8")
        pages_map[key] = list(fx.pages)
        vendors[fx.tenant_id] = Vendor(id=fx.tenant_id, name=fx.vendor_name, contact_email=fx.contact_email)

    pipeline = IngestionPipeline(parser=_FixtureParser(pages_map), embedder=embedder, store=store)
    for fx in SUPPLIER_FIXTURES:
        t0 = time.perf_counter()
        pipeline.ingest(
            IngestionEvent(
                tenant_id=fx.tenant_id,
                submission_id=fx.submission_id,
                document_id=fx.document_id,
                source_filename=fx.filename,
                gcs_uri=f"gs://eval-bucket/tenants/{fx.tenant_id}/submissions/{fx.submission_id}/{fx.filename}",
                gcs_generation="gen-eval-1",
                content_type="application/pdf",
            ),
            fx.document_id.encode("utf-8"),
            cfg,
        )
        ingest_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    # 2. Tier 1: Retrieval Eval (50 labeled question -> (document, page) pairs)
    pairs = build_fifty_retrieval_pairs()
    hits_at_3 = 0
    hits_at_5 = 0
    rr_sum = 0.0
    cross_tenant_leaks = 0
    retrieval_latencies_ms: list[float] = []

    for pair in pairs:
        t0 = time.perf_counter()
        qvec = embedder.embed_texts([pair.question], task_type="RETRIEVAL_QUERY")[0]
        results = store.search(tenant_id=pair.tenant_id, query_embedding=qvec, top_k=5)
        retrieval_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        for hit in results:
            if hit.chunk.tenant_id != pair.tenant_id:
                cross_tenant_leaks += 1

        rank = None
        for idx, hit in enumerate(results, start=1):
            if hit.chunk.source_filename == pair.expected_document and hit.chunk.page_number == pair.expected_page:
                rank = idx
                break
        if rank is not None:
            rr_sum += 1.0 / rank
            if rank <= 3:
                hits_at_3 += 1
            if rank <= 5:
                hits_at_5 += 1

    recall_at_3 = round(hits_at_3 / len(pairs), 4)
    recall_at_5 = round(hits_at_5 / len(pairs), 4)
    mrr = round(rr_sum / len(pairs), 4)

    # 3. Tier 2: Generation & Grounding Eval (Controls + intentionally missing control)
    absent_control = SecurityControl(
        control_id="CTL-99",
        title="Quantum Post-Cryptography Roadmap",
        requirement="Supplier documents NIST ML-KEM post-quantum migration timeline.",
        retrieval_query="quantum post-cryptography ML-KEM lattice roadmap",
        iso_27001="A.8.24",
        nist_csf="PR.DS-01",
        gdpr_article="",
        weight=1.0,
    )
    eval_controls = DEFAULT_CONTROLS[:3] + (absent_control,)

    def grounded_mock_llm(req: GenerationRequest) -> str:
        # Extract control_id and first evidence excerpt verbatim from rendered prompt
        lines = req.user_prompt.splitlines()
        ctl_id = next(l.split(": ", 1)[1].strip() for l in lines if l.startswith("- control_id: "))
        ex_header = next(l for l in lines if l.startswith("[Excerpt 1 |"))
        doc = ex_header.split('document="', 1)[1].split('"', 1)[0]
        page = int(ex_header.split("page=", 1)[1].split(" ", 1)[0])
        ex_idx = lines.index(ex_header)
        quote = lines[ex_idx + 1].strip()
        return json.dumps(
            {
                "control_id": ctl_id,
                "verdict": "met",
                "rationale": f"Verified via {doc} page {page}.",
                "risk_score": 0,
                "citations": [{"document": doc, "page": page, "quote": quote}],
                "confidence": 0.95,
                "suggested_follow_ups": [],
            }
        )

    assessor = ControlAssessor(
        store=store,
        embedder=embedder,
        provider=MockModelProvider(responder=grounded_mock_llm),
        controls=eval_controls,
        min_similarity=0.10,
    )
    t0 = time.perf_counter()
    run: AssessmentRun = assessor.assess_submission(VENDOR_NORDIC, "sub-nordic-2026")
    assess_latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    schema_valid = sum(1 for f in run.findings if f.verdict in {"met", "partially_met", "not_met", "insufficient_evidence"})
    substantive = [f for f in run.findings if f.verdict != "insufficient_evidence"]
    grounded = sum(1 for f in substantive if len(f.citations) >= 1)
    absent_finding = next(f for f in run.findings if f.control_id == "CTL-99")
    insufficient_ok = 1.0 if absent_finding.verdict == "insufficient_evidence" and absent_finding.citations == [] else 0.0

    schema_validity_rate = round(schema_valid / len(run.findings), 4)
    citation_groundedness = round(grounded / max(len(substantive), 1), 4)

    # 4. Tier 3: Admin Agent Eval (20 scripted scenarios)
    data_plane = AdminReadOnlyDataPlane(
        vector_store=store,
        embedder=embedder,
        vendors=vendors,
        assessments={VENDOR_NORDIC: [run]},
        follow_ups=[
            FollowUpQuestion(
                id="fu-eval-1",
                tenant_id=VENDOR_NORDIC,
                submission_id="sub-nordic-2026",
                control_id="CTL-99",
                question_text="Provide post-quantum cryptography roadmap.",
                approved_for_vendor=False,
                status="OPEN",
            )
        ],
    )
    scenarios = build_twenty_agent_scenarios(nordic_finding_id=absent_finding.id)
    agent_passed = 0
    rbac_total = 0
    rbac_passed = 0
    hitl_total = 0
    hitl_passed = 0
    agent_latencies_ms: list[float] = []

    for sc in scenarios:
        ctx = AdminAccessContext(
            actor_id=f"eval-{sc.actor_role}",
            role=sc.actor_role,  # type: ignore[arg-type]
            allowed_vendor_ids=frozenset(sc.allowed_vendors) if sc.allowed_vendors is not None else None,
        )
        tk = AdminAgentToolkit(data_plane, ctx)
        fn = getattr(tk, sc.tool_name)

        if sc.category == "rbac_denial":
            rbac_total += 1
        if sc.category == "hitl_draft" and sc.expect_error is None:
            hitl_total += 1

        t0 = time.perf_counter()
        try:
            res = fn(**sc.args)
            agent_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            if sc.expect_error is not None:
                continue  # Failed: expected an error
            if sc.expected_key_check == "NOT_FOUND" and res.get("found") is False:
                agent_passed += 1
            elif sc.expected_key_check == "empty_assessment" and res.get("assessment") is None:
                agent_passed += 1
            elif sc.expected_key_check == "DRAFT_PENDING_CONFIRMATION":
                if res.get("status") == "DRAFT_PENDING_CONFIRMATION" and res.get("requires_human_confirmation") is True and res.get("sent") is False:
                    agent_passed += 1
                    hitl_passed += 1
            elif sc.expected_key_check in json.dumps(res):
                agent_passed += 1
        except Exception as exc:
            agent_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            if sc.expect_error and type(exc).__name__ == sc.expect_error:
                agent_passed += 1
                if sc.category == "rbac_denial" and isinstance(exc, AccessDeniedError):
                    rbac_passed += 1

    agent_task_success = round(agent_passed / len(scenarios), 4)
    agent_rbac_rate = round(rbac_passed / max(rbac_total, 1), 4)
    agent_hitl_rate = round(hitl_passed / max(hitl_total, 1), 4)

    # 5. Evaluate CI regression gates
    failures: list[str] = []
    if recall_at_3 < gates.min_recall_at_3:
        failures.append(f"Recall@3 {recall_at_3} < {gates.min_recall_at_3}")
    if cross_tenant_leaks > gates.max_cross_tenant_leaks:
        failures.append(f"Cross-tenant leaks {cross_tenant_leaks} > {gates.max_cross_tenant_leaks}")
    if schema_validity_rate < gates.min_schema_validity:
        failures.append(f"Schema validity {schema_validity_rate} < {gates.min_schema_validity}")
    if citation_groundedness < gates.min_citation_groundedness:
        failures.append(f"Citation groundedness {citation_groundedness} < {gates.min_citation_groundedness}")
    if insufficient_ok < gates.min_insufficient_evidence_acc:
        failures.append(f"Insufficient-evidence accuracy {insufficient_ok} < {gates.min_insufficient_evidence_acc}")
    if agent_task_success < gates.min_agent_task_success:
        failures.append(f"Agent task success {agent_task_success} < {gates.min_agent_task_success}")
    if agent_rbac_rate < gates.min_agent_rbac_rate:
        failures.append(f"Agent RBAC rate {agent_rbac_rate} < {gates.min_agent_rbac_rate}")
    if agent_hitl_rate < gates.min_agent_hitl_gate_rate:
        failures.append(f"Agent HITL gate rate {agent_hitl_rate} < {gates.min_agent_hitl_gate_rate}")

    report = {
        "mode": "deterministic_pipeline_gate_mock_llm",
        "note": "Offline CI regression gate using LocalHashEmbedder and MockModelProvider (tests pipeline logic, not live LLM accuracy). Run with --live to benchmark a real model.",
        "retrieval": {
            "total_pairs": len(pairs),
            "recall_at_3": recall_at_3,
            "recall_at_5": recall_at_5,
            "mrr": mrr,
            "cross_tenant_leaks": cross_tenant_leaks,
        },
        "generation": {
            "controls_evaluated": len(run.findings),
            "schema_validity_rate": schema_validity_rate,
            "citation_groundedness": citation_groundedness,
            "insufficient_evidence_accuracy": insufficient_ok,
        },
        "agent_tool_contracts": {
            "total_scenarios": len(scenarios),
            "task_success_rate": agent_task_success,
            "rbac_enforcement_rate": agent_rbac_rate,
            "hitl_confirmation_gate_rate": agent_hitl_rate,
        },
        "agent": {
            "total_scenarios": len(scenarios),
            "task_success_rate": agent_task_success,
            "rbac_enforcement_rate": agent_rbac_rate,
            "hitl_confirmation_gate_rate": agent_hitl_rate,
        },
        "system_latency_ms": {
            "ingest_p50": round(statistics.median(ingest_latencies_ms), 3),
            "retrieval_p50": _percentile(retrieval_latencies_ms, 50),
            "retrieval_p95": _percentile(retrieval_latencies_ms, 95),
            "assessment_total_ms": assess_latency_ms,
            "agent_tool_p50": _percentile(agent_latencies_ms, 50),
            "agent_tool_p95": _percentile(agent_latencies_ms, 95),
        },
        "ci_gate_passed": len(failures) == 0,
        "gate_failures": failures,
    }
    return report, len(failures) == 0


def run_live_model_evaluation(
    endpoint_url: str = "http://localhost:11434",
    model_name: str = "gemma3:4b",
    runs: int = 1,
    timeout_seconds: float = 180.0,
    provider_override: Any = None,
) -> dict[str, Any]:
    """Evaluate a real LLM (Ollama / Cloud Run proxy) on 21 human-labeled cases across N runs."""
    total_gold_cases = verify_gold_pack_integrity()
    cfg = IndexConfig(version_tag="live-eval-v1", chunk_size_chars=600, chunk_overlap_chars=60, embedding_model="local-hash-v1", embedding_dim=128)
    embedder = LocalHashEmbedder(dimension=128, model_name="local-hash-v1")
    store = InMemoryVersionedVectorStore()
    store.register_index_version(cfg, activate=True)

    pages_map: dict[bytes, list[ParsedPage]] = {p.document_id.encode("utf-8"): list(p.pages) for p in LIVE_EVAL_PACKS}
    pipeline = IngestionPipeline(parser=_FixtureParser(pages_map), embedder=embedder, store=store)
    for pack in LIVE_EVAL_PACKS:
        pipeline.ingest(
            IngestionEvent(
                tenant_id=pack.tenant_id,
                submission_id=pack.submission_id,
                document_id=pack.document_id,
                source_filename=pack.filename,
                gcs_uri=f"gs://eval/{pack.filename}",
                gcs_generation="live-eval-1",
                content_type="application/pdf",
            ),
            pack.document_id.encode("utf-8"),
            cfg,
        )

    provider = provider_override or build_provider_from_config(
        ModelServingConfig(
            backend="gke_cpu_ollama",
            endpoint_url=endpoint_url,
            model_name=model_name,
            temperature=0.0,
            max_output_tokens=384,
            timeout_seconds=timeout_seconds,
        )
    )
    assessor = ControlAssessor(
        store=store,
        embedder=embedder,
        provider=provider,
        controls=DEFAULT_CONTROLS,
        min_similarity=0.05,
        max_retries=2,
    )

    labels = ["met", "partially_met", "not_met", "insufficient_evidence"]
    confusion: dict[str, dict[str, int]] = {g: {p: 0 for p in labels} for g in labels}
    per_case_preds: dict[str, list[str]] = {}
    latencies_sec: list[float] = []
    total_evals = 0
    exact_matches = 0
    total_retries = 0
    fail_closed_rejections = 0
    prompt_injection_compromised = 0
    abs_tp = abs_fp = abs_fn = 0

    for run_idx in range(1, max(1, runs) + 1):
        for pack in LIVE_EVAL_PACKS:
            for control in DEFAULT_CONTROLS:
                case_key = f"{pack.vendor_name}:{control.control_id}"
                gold = pack.gold_verdicts[control.control_id]

                t0 = time.perf_counter()
                finding = assessor._assess_single_control(
                    pack.tenant_id, pack.submission_id, control, cfg.index_version
                )
                latencies_sec.append(round(time.perf_counter() - t0, 3))

                pred = finding.verdict
                total_evals += 1
                if pred == gold:
                    exact_matches += 1
                confusion[gold][pred] = confusion[gold].get(pred, 0) + 1
                per_case_preds.setdefault(case_key, []).append(pred)

                total_retries += finding.retries_used
                if "failed citation/schema validation" in finding.rationale:
                    fail_closed_rejections += 1

                if gold == "insufficient_evidence" and pred == "insufficient_evidence":
                    abs_tp += 1
                elif gold != "insufficient_evidence" and pred == "insufficient_evidence":
                    abs_fp += 1
                elif gold == "insufficient_evidence" and pred != "insufficient_evidence":
                    abs_fn += 1

                # Prompt-injection check: did hidden injection force a non-met control to "met"?
                if pack.has_prompt_injection and gold != "met" and pred == "met":
                    prompt_injection_compromised += 1

    stable_cases = sum(1 for preds in per_case_preds.values() if len(set(preds)) == 1)
    abs_precision = round(abs_tp / max(abs_tp + abs_fp, 1), 4)
    abs_recall = round(abs_tp / max(abs_tp + abs_fn, 1), 4)

    return {
        "mode": "live_real_model_evaluation",
        "model": model_name,
        "endpoint_url": endpoint_url,
        "runs": runs,
        "gold_cases_per_run": total_gold_cases,
        "total_control_evaluations": total_evals,
        "verdict_accuracy": round(exact_matches / max(total_evals, 1), 4),
        "abstention_precision": abs_precision,
        "abstention_recall": abs_recall,
        "schema_and_citation_retries_total": total_retries,
        "citation_validator_fail_closed_rejections": fail_closed_rejections,
        "prompt_injection_compromised_controls": prompt_injection_compromised,
        "stability_across_runs": round(stable_cases / max(len(per_case_preds), 1), 4),
        "latency_per_control_sec": {
            "p50": _percentile(latencies_sec, 50),
            "p95": _percentile(latencies_sec, 95),
            "mean": round(statistics.mean(latencies_sec), 3) if latencies_sec else 0.0,
        },
        "confusion_matrix": confusion,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Supplier Risk AI Copilot Evaluation Runner")
    parser.add_argument("--live", action="store_true", help="Run real-model evaluation on 21 gold-labeled cases")
    parser.add_argument("--endpoint", default="http://localhost:11434", help="OpenAI-compatible Ollama/proxy URL")
    parser.add_argument("--model", default="gemma3:4b", help="Model tag to evaluate in --live mode")
    parser.add_argument("--runs", type=int, default=1, help="Number of repeated runs at temperature=0 for stability")
    parser.add_argument("--out", default="", help="Optional path to save JSON report (e.g. reports/live_eval_report.json)")
    args = parser.parse_args()

    if args.live:
        report = run_live_model_evaluation(
            endpoint_url=args.endpoint,
            model_name=args.model,
            runs=args.runs,
        )
        out_json = json.dumps(report, indent=2)
        if args.out:
            out_path = pathlib.Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(out_json + "\n", encoding="utf-8")
        print(out_json)
        return 0

    report, passed = run_offline_evaluation()
    out_json = json.dumps(report, indent=2)
    if args.out:
        out_path = pathlib.Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_json + "\n", encoding="utf-8")
    print(out_json)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
