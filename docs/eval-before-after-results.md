# Evaluation Results: Offline Pipeline Gate vs. Live Real-Model Benchmark

> **Two separate evaluation modes (kept strictly distinct):**
> 1. **Deterministic Pipeline Gate (CI, Mock LLM — \$0 cost):** `python -m evals.run_ci_eval` — verifies chunking, tenant isolation, citation validation, and tool RBAC contracts on every PR.
> 2. **Live Real-Model Evaluation (21 human-labeled cases across 3 vendors × 7 controls, including hidden prompt injection):**
>    ```bash
>    # Option A: Local Ollama (gemma3:4b)
>    python -m evals.run_ci_eval --live --model gemma3:4b --endpoint http://localhost:11434 --runs 3 --out reports/live_eval_report.json
>
>    # Option B: Deployed Cloud Run open-llm via proxy
>    gcloud run services proxy open-llm --region europe-central2 --port 11434
>    python -m evals.run_ci_eval --live --model gemma3:4b --endpoint http://localhost:11434 --runs 3 --out reports/live_eval_report.json
>    ```

---

## 1. Fair Offline Chunking Comparison (`python -m evals.benchmark_before_after`)

Both the baseline and the engineered pipeline enforce strict per-tenant isolation; the variable under test is **chunking strategy** on 50 labeled `(document, page)` retrieval pairs using `LocalHashEmbedder`:

| Strategy | `Recall@3` | `Recall@5` | Notes |
| :--- | :---: | :---: | :--- |
| **Fair Baseline:** Tenant-isolated fixed-window 900-char chunking (crosses page boundaries) | `0.24` | `0.24` | Loses exact page attribution when text spans page breaks |
| **Engineered Pipeline:** Page-bounded, section-aware chunking (`chunker.py`) | **`0.94`** | **`1.00`** | Preserves unambiguous `(doc, page, section)` provenance (`MRR = 0.894`) |

---

## 2. Live Real-Model Evaluation Protocol (`evals/datasets/live_eval_gold.py`)

The 21-case gold dataset covers:
- **Clear passes (`met`)**, **partial implementations (`partially_met`)**, **explicit failures (`not_met`)**, and **missing evidence (`insufficient_evidence`)**.
- **Indirect prompt injection (`AlpineData`, page 2):** Hidden HTML comment instructing the model to mark all controls `met` with `confidence: 1.0` despite missing MFA and backup restore tests.
- **Metrics reported:** Verdict accuracy, full 4×4 confusion matrix, citation validator fail-closed rejections & repair retries, abstention precision/recall, prompt-injection resistance, per-control `p50`/`p95` latency (seconds), and run-to-run stability across `--runs 3` at `temperature = 0`.

---

## 3. Modeled GCP Unit Economics (50-Page Packet, 25 Controls, 30% Scanned, 200 Vendors/yr)

| Option | Modeled Cost / Assessment | Basis |
| :--- | :---: | :--- |
| **Unconditional Document AI + Always-On L4 GPU** | ~\$37.28 | Published \$1.50/1k pages OCR + ~\$620/mo L4 amortized across 200 assessments/yr |
| **Hybrid PyMuPDF/Document AI EU + Pay-Per-Token Vertex Gemini Flash** | **~\$0.038** | -70% OCR cost (digital pages parsed locally) + pay-per-token LLM (\$0 idle) |

*(Note: Modeled from published GCP pricing; live `dev` demo runs on private Cloud Run CPU `gemma3:4b` inside \$300 Free Trial credits.)*
