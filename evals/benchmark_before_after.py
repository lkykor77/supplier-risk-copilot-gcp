"""Fair Before-vs-After Pipeline Benchmark (Offline Deterministic Harness + Modeled GCP Unit Cost).

Compares a FAIR baseline (tenant-isolated fixed-window chunking that crosses page boundaries)
against our engineered pipeline (tenant-isolated page-bounded, section-aware chunking).
Note: Uses LocalHashEmbedder for fast offline CI reproducibility; run `python -m evals.run_ci_eval --live`
to benchmark a real LLM (e.g., Gemma 3 4B via Ollama or Cloud Run proxy) on 21 gold-labeled cases.

Usage:
    python -m evals.benchmark_before_after
"""

from __future__ import annotations

import json
import statistics
import time
from typing import Any

from evals.datasets.fictional_suppliers import SUPPLIER_FIXTURES, build_fifty_retrieval_pairs
from evals.run_ci_eval import run_offline_evaluation
from services.ingestion_worker.embedder import LocalHashEmbedder


def _run_fair_fixed_window_baseline(embedder: LocalHashEmbedder) -> dict[str, Any]:
    """Fair baseline: enforces tenant isolation properly, but concatenates pages before fixed-window
    900-char chunking (a common naive RAG implementation that loses exact page provenance)."""
    pairs = build_fifty_retrieval_pairs()
    chunks_by_tenant: dict[str, list[tuple[str, int, tuple[float, ...]]]] = {}

    for fx in SUPPLIER_FIXTURES:
        # Concatenate pages with character-offset tracking -> chunks cross page boundaries
        page_starts: list[tuple[int, int]] = []
        parts: list[str] = []
        cursor = 0
        for p in fx.pages:
            page_starts.append((cursor, p.page_number))
            parts.append(p.text)
            cursor += len(p.text) + 1
        full_text = "\n".join(parts)

        step = 900
        for i in range(0, len(full_text), step):
            snippet = full_text[i : i + step]
            # Assign chunk to the page where it starts (loses accuracy when content sits on the next page)
            start_page = 1
            for offset, pnum in page_starts:
                if offset <= i:
                    start_page = pnum
            vec = embedder.embed_texts([snippet])[0]
            chunks_by_tenant.setdefault(fx.tenant_id, []).append((fx.filename, start_page, vec))

    hits_at_3 = 0
    hits_at_5 = 0
    latencies_ms: list[float] = []

    for pair in pairs:
        t0 = time.perf_counter()
        qvec = embedder.embed_texts([pair.question])[0]
        scored = [
            (sum(a * b for a, b in zip(qvec, vec)), doc_name, page_num)
            for doc_name, page_num, vec in chunks_by_tenant.get(pair.tenant_id, [])
        ]
        scored.sort(key=lambda x: x[0], reverse=True)
        top5 = scored[:5]
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        rank = None
        for idx, (_, doc_name, page_num) in enumerate(top5, start=1):
            if doc_name == pair.expected_document and page_num == pair.expected_page:
                rank = idx
                break
        if rank is not None:
            if rank <= 3:
                hits_at_3 += 1
            if rank <= 5:
                hits_at_5 += 1

    return {
        "description": "Tenant-isolated fixed-window 900-char chunking crossing page boundaries (fair baseline)",
        "total_pairs": len(pairs),
        "recall_at_3": round(hits_at_3 / len(pairs), 4),
        "recall_at_5": round(hits_at_5 / len(pairs), 4),
        "retrieval_p50_ms": round(statistics.median(latencies_ms), 3),
    }


def compute_unit_economics_model() -> dict[str, Any]:
    """Modeled GCP unit-cost comparison (published pricing, 50-page packet, 25 controls, 30% scanned)."""
    pages_per_assessment = 50
    controls = 25
    in_tokens = controls * 3000
    out_tokens = controls * 300

    all_docai_ocr = pages_per_assessment * (1.50 / 1000.0)  # $0.075
    hybrid_ocr = (pages_per_assessment * 0.30) * (1.50 / 1000.0)  # $0.0225
    gemini_flash_llm = (in_tokens / 1_000_000) * 0.15 + (out_tokens / 1_000_000) * 0.60  # $0.01575
    always_on_l4_amortized_200yr = 7440.0 / 200.0  # $37.20/assessment at low 200/yr volume

    return {
        "note": "Modeled estimate from published GCP pricing (not live billing invoice).",
        "assumptions": {
            "pages_per_assessment": pages_per_assessment,
            "controls_per_assessment": controls,
            "scanned_page_ratio": 0.30,
            "annual_assessments": 200,
        },
        "all_docai_plus_always_on_l4_usd": round(all_docai_ocr + always_on_l4_amortized_200yr, 2),
        "hybrid_ocr_plus_pay_per_token_gemini_usd": round(hybrid_ocr + gemini_flash_llm, 4),
        "ocr_only_savings_pct": round((1.0 - hybrid_ocr / all_docai_ocr) * 100.0, 1),
    }


def main() -> None:
    embedder = LocalHashEmbedder(dimension=128, model_name="local-hash-v1")
    baseline = _run_fair_fixed_window_baseline(embedder)
    after_report, passed = run_offline_evaluation()
    economics = compute_unit_economics_model()

    print(
        json.dumps(
            {
                "before_fair_fixed_window_baseline": baseline,
                "after_page_bounded_pipeline_gate": after_report,
                "modeled_gcp_unit_economics": economics,
                "ci_gate_passed": passed,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
