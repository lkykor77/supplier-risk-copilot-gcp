"""Reproducible Before-vs-After Benchmark for Prompt 10 (Offline Measured + Modeled GCP Unit Economics).

Compares:
  - BEFORE (Naive Baseline): cross-page naive chunking without tenant filter, unvalidated LLM output,
    unconditional Document AI OCR on 100% of pages, always-on L4 GPU serving.
  - AFTER (Engineered GCP Pipeline): page-bounded section-aware chunking, strict tenant isolation,
    verbatim citation validation + repair retries + insufficient_evidence short-circuit,
    Hybrid OCR (PyMuPDF + Document AI EU for scans), and Vertex AI Gemini Flash EU.

Usage:
    python -m evals.benchmark_before_after
"""

from __future__ import annotations

import json
import statistics
import time
from typing import Any

from evals.datasets.fictional_suppliers import (
    SUPPLIER_FIXTURES,
    VENDOR_NORDIC,
    build_fifty_retrieval_pairs,
)
from evals.run_ci_eval import run_offline_evaluation
from services.ingestion_worker.embedder import LocalHashEmbedder
from services.ingestion_worker.models import DocumentChunk, IndexConfig


def _run_naive_before_retrieval(embedder: LocalHashEmbedder) -> dict[str, Any]:
    """Simulate a naive baseline: concatenates all pages per doc (losing page boundaries),
    uses coarse 1200-char slicing, and searches a shared un-filtered index across all vendors."""
    pairs = build_fifty_retrieval_pairs()
    naive_chunks: list[tuple[str, str, int, tuple[float, ...]]] = []  # (tenant, doc, approx_page, vec)

    for fx in SUPPLIER_FIXTURES:
        # Naive bug 1: concatenate entire document into one blob -> page attribution drifts
        full_text = "\n".join(p.text for p in fx.pages)
        step = 900
        for i in range(0, len(full_text), step):
            snippet = full_text[i : i + step]
            # Naive page guess based on character offset
            approx_page = max(1, min(len(fx.pages), (i // 350) + 1))
            vec = embedder.embed_texts([snippet])[0]
            naive_chunks.append((fx.tenant_id, fx.filename, approx_page, vec))

    hits_at_3 = 0
    hits_at_5 = 0
    cross_tenant_leaks = 0
    latencies_ms: list[float] = []

    for pair in pairs:
        t0 = time.perf_counter()
        qvec = embedder.embed_texts([pair.question])[0]
        scored = []
        for tenant_id, doc_name, approx_page, vec in naive_chunks:
            # Naive bug 2: missing tenant_id filter in vector search!
            dot = sum(a * b for a, b in zip(qvec, vec))
            scored.append((dot, tenant_id, doc_name, approx_page))
        scored.sort(key=lambda x: x[0], reverse=True)
        top5 = scored[:5]
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        for _, t_id, _, _ in top5:
            if t_id != pair.tenant_id:
                cross_tenant_leaks += 1

        rank = None
        for idx, (_, t_id, doc_name, approx_page) in enumerate(top5, start=1):
            if t_id == pair.tenant_id and doc_name == pair.expected_document and approx_page == pair.expected_page:
                rank = idx
                break
        if rank is not None:
            if rank <= 3:
                hits_at_3 += 1
            if rank <= 5:
                hits_at_5 += 1

    return {
        "total_pairs": len(pairs),
        "recall_at_3": round(hits_at_3 / len(pairs), 4),
        "recall_at_5": round(hits_at_5 / len(pairs), 4),
        "cross_tenant_leaks_in_top5": cross_tenant_leaks,
        "retrieval_p50_ms": round(statistics.median(latencies_ms), 3),
    }


def compute_unit_economics_comparison() -> dict[str, Any]:
    """Transparent GCP unit-economics model for 1 vendor assessment (50 pages, 25 controls)
    and annual 200-vendor portfolio (10,000 pages/yr)."""
    pages_per_assessment = 50
    controls = 25
    in_tokens = controls * 3000  # 75,000 input tokens
    out_tokens = controls * 300  # 7,500 output tokens

    # BEFORE: Unconditional Document AI ($1.50 / 1,000 pages) + always-on L4 GPU (~$620/mo = $7,440/yr / 200 assessments)
    before_ocr_per_assessment = pages_per_assessment * (1.50 / 1000.0)  # $0.075
    before_llm_amortized_per_assessment = 7440.0 / 200.0  # $37.20
    before_total_per_assessment = round(before_ocr_per_assessment + before_llm_amortized_per_assessment, 4)

    # AFTER: Hybrid OCR (70% digital PyMuPDF $0 + 30% scanned Document AI EU) + Vertex Gemini Flash EU
    after_ocr_per_assessment = (pages_per_assessment * 0.30) * (1.50 / 1000.0)  # $0.0225
    after_llm_per_assessment = (in_tokens / 1_000_000) * 0.15 + (out_tokens / 1_000_000) * 0.60  # $0.01575
    after_total_per_assessment = round(after_ocr_per_assessment + after_llm_per_assessment, 4)

    return {
        "assumptions": {
            "pages_per_assessment": pages_per_assessment,
            "controls_per_assessment": controls,
            "scanned_page_ratio": 0.30,
            "annual_assessments": 200,
        },
        "before_naive_cloud": {
            "ocr_cost_per_assessment_usd": round(before_ocr_per_assessment, 4),
            "llm_cost_per_assessment_usd": round(before_llm_amortized_per_assessment, 2),
            "total_cost_per_assessment_usd": round(before_total_per_assessment, 2),
        },
        "after_engineered_gcp": {
            "ocr_cost_per_assessment_usd": round(after_ocr_per_assessment, 4),
            "llm_cost_per_assessment_usd": round(after_llm_per_assessment, 4),
            "total_cost_per_assessment_usd": round(after_total_per_assessment, 4),
            "cost_reduction_pct": round((1.0 - after_total_per_assessment / before_total_per_assessment) * 100.0, 2),
        },
    }


def main() -> None:
    embedder = LocalHashEmbedder(dimension=128, model_name="local-hash-v1")
    before_retrieval = _run_naive_before_retrieval(embedder)
    after_report, passed = run_offline_evaluation()
    economics = compute_unit_economics_comparison()

    summary = {
        "before_naive_baseline": {
            "retrieval": before_retrieval,
            "generation_unvalidated_note": "No verbatim citation check, no schema retry, no insufficient_evidence short-circuit",
        },
        "after_engineered_pipeline": after_report,
        "unit_economics_modeled_gcp": economics,
        "ci_gate_passed": passed,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
