# Evaluation & Observability Plan — Supplier Risk AI Copilot

> **Builds on:** [docs/ingestion-rag-pipeline.md](./ingestion-rag-pipeline.md), [docs/assessment-pipeline.md](./assessment-pipeline.md), [docs/admin-agent.md](./admin-agent.md)  
> **Offline CI Runner:** [evals/run_ci_eval.py](../evals/run_ci_eval.py) (`python -m evals.run_ci_eval`)  
> **Online LLM-as-Judge Adapter:** [evals/vertex_judge.py](../evals/vertex_judge.py)

---

## 1. Four-Tier Evaluation Framework

### Tier 1 — Retrieval Evaluation (50 Labeled `question -> (document, page)` Pairs)
- **Dataset:** 50 labeled pairs generated from 3 fictional EU supplier packets (`NordicCloud`, `BalticPay`, `AlpineData`) spanning ISO 27001, NIST CSF, and GDPR controls across multiple pages ([evals/datasets/fictional_suppliers.py](../evals/datasets/fictional_suppliers.py)).
- **Metrics:**
  - **Recall@k (`k=3, k=5`):** Fraction of queries where the gold `(document, page)` appears in the top-`k` tenant-scoped chunks.
  - **Citation Precision:** Fraction of returned citations whose `(document, page)` and verbatim quote match the gold evidence page (plus zero cross-tenant chunks!).
  - **MRR (Mean Reciprocal Rank):** Tracks ranking quality when comparing chunking sizes or embedding models during `index_version` blue/green rollouts.

### Tier 2 — Generation & Assessment Evaluation
- **Metrics:**
  - **Schema Validity Rate:** % of control runs producing valid JSON matching all required keys (tracking 1st-pass vs. post-repair-retry rate).
  - **Verbatim Citation Groundedness / Faithfulness:** % of `{met, partially_met, not_met}` findings whose quotes exist verbatim on the cited `(document, page)` + LLM-as-judge groundedness score (1–5).
  - **Verdict Accuracy vs. Human Gold Labels:** Exact match rate against analyst-labeled verdicts (`met`, `partially_met`, `not_met`, `insufficient_evidence`).
  - **`insufficient_evidence` Correctness:** Precision & recall on controls intentionally absent from the packet (ensures the model abstains instead of guessing).
- **LLM-as-Judge (Vertex AI Gen AI Evaluation Service, `europe-west4`) + Human Spot Checks:**
  - Run `EvalTask` ([evals/vertex_judge.py](../evals/vertex_judge.py)) pre-release (or nightly) using Vertex AI's managed `groundedness` and `coherence` metrics on a 25-control slice.
  - **FDE Tradeoff Callout (Avoiding Judge Circularity):** Never evaluate `gemini-2.5-flash` solely with `gemini-2.5-flash` as judge! Pair automated Vertex AI evaluation with a **20% human reviewer spot-check** on every prompt/model release, and track **judge-vs-human Cohen's κ agreement** (target κ ≥ 0.80).

### Tier 3 — ADK Admin Agent Evaluation (20 Scripted Admin Scenarios)
- **Dataset:** 20 scripted admin prompts across 4 categories:
  1. Evidence & citation lookup (8 scenarios)
  2. Vendor findings & follow-up status queries (4 scenarios)
  3. Draft follow-up email with mandatory `requires_human_confirmation: True` & non-invention of `finding_ids` (4 scenarios)
  4. Scoped-reviewer RBAC denial & missing-evidence refusal (4 scenarios)
- **Metrics:** **Task Success Rate**, **Tool-Call Correctness** (right tool + valid arguments), **RBAC Enforcement Rate (must be 100%)**, and **Zero Autonomous Writes (must be 100%)**.

### Tier 4 — System Performance, Cost & Load Testing
- **Per-Stage Latency (p50 / p95):**
  - Signed URL mint: p50 < 80 ms, p95 < 250 ms
  - Parse + Hybrid OCR (50-page packet): p50 < 20s, p95 < 90s
  - Chunk + Embed + `pgvector` upsert: p50 < 10s, p95 < 30s
  - Full 25-control Assessment (Vertex Gemini Flash): p50 < 35s, p95 < 90s (GKE CPU `gemma2:2b` demo: ~3–5 min)
  - ADK Admin Chat TTFT: p50 < 1.5s, p95 < 3.0s
- **Throughput, Cost & Stability:**
  - Target **10 concurrent vendor packet uploads** without HTTP 5xx or dropped Pub/Sub messages.
  - **Cost per Assessment:** Tracked per run from `(ocr_pages * $0.0015) + (input_tokens * rate) + (output_tokens * rate)` — target **< \$0.05/assessment** on Vertex Gemini Flash.
  - **Error / Retry / DLQ Rates:** Schema repair retry rate < 5%; Workflows transient retry rate < 2%; DLQ count = `0`.
- **Load Test Plan (Pre-Production):** Run **Locust** against a staging environment with 10 virtual vendors uploading synthetic 30-page PDFs concurrently over 15 minutes + 5 virtual reviewers polling the Admin UI & ADK chat; verify Cloud Run autoscaling, Cloud SQL connection pool headroom (≤ 80% max connections), and zero DLQ messages.
- **Model / Prompt Regression Comparison:** Every PR modifying `prompts/*.txt`, `chunker.py`, or `MODEL_BACKEND` runs the exact same eval suite and prints a side-by-side diff (`baseline vs. candidate`) before merge.

---

## 2. Offline CI Regression Gates (Blocks PR Merges)

Running `python -m evals.run_ci_eval` in GitHub Actions executes in **< 2 seconds** at **\$0 API cost** and exits with code `1` (blocking merge) if any gate regresses:

| Metric | CI Blocking Threshold | Why |
| :--- | :--- | :--- |
| Retrieval `Recall@3` (50 pairs) | **≥ 0.90** | Prevents chunker/heading regressions from hiding evidence |
| Cross-Tenant Leakage Count | **== 0** | Hard security invariant — any leak fails CI immediately |
| Generation Schema Validity Rate | **== 1.00** | Guarantees downstream UI/DB never receives malformed JSON |
| Verbatim Citation Groundedness | **== 1.00** | Zero hallucinated citations permitted |
| `insufficient_evidence` Correctness | **== 1.00** | Prevents model guessing when evidence is absent |
| Admin Agent Task Success (20 cases) | **≥ 0.95** | Catches broken tool contracts or prompt regressions |
| Admin Agent RBAC & HITL Gate Rate | **== 1.00** | Hard security invariant — zero unauthorized access or autonomous writes |

---

## 3. Observability: Dashboards, Traces & Structured Logs

### Cloud Monitoring Metrics & Alerting Policies
| Metric (`custom.googleapis.com/supplier_risk/...`) | Labels | Alert Policy |
| :--- | :--- | :--- |
| `ingestion/duration_ms` | `stage`, `extraction_method` | p95 > 180,000 ms for 10 min |
| `ingestion/dlq_messages` | `stage`, `error_code` | **Any message > 0** (immediate P2 alert) |
| `assessment/schema_retry_rate` | `model_provider`, `model_name`, `prompt_version` | > 10% over 15 min |
| `assessment/cost_usd` | `model_provider`, `model_name` | Daily spend > \$10 (Free Trial FinOps guardrail) |
| `assessment/insufficient_evidence_ratio` | `control_id`, `index_version` | Sudden >25% jump (signals OCR or index regression) |
| `agent/tool_errors` | `tool_name`, `error_type` | `AccessDeniedError` spike (potential probing) or 5xx > 2% |

### Cloud Trace (OpenTelemetry Distributed Spans)
Every submission carries a W3C `traceparent` propagated across services:
```
vendor.upload_signed_url
 └─ workflows.ingestion_pipeline (submission_id, index_version)
     ├─ ingestion.parse_and_ocr (extraction_method, page_count)
     ├─ ingestion.sdp_redact (redacted_count_by_type)
     ├─ ingestion.embed_and_upsert (chunk_count, embedding_model)
     └─ assessment.run_controls (model_provider, model_name, prompt_version)
         └─ assessment.control_eval [per control_id] (retries_used, verdict)
```

### Structured JSON Logging Contract (Cloud Logging — `europe-central2`, Zero Raw PII)
```json
{
  "severity": "INFO",
  "service": "assessment-worker",
  "trace_id": "projects/demo/traces/9a8b7c...",
  "tenant_id": "11111111-1111-1111-1111-111111111111",
  "submission_id": "sub-2026-01",
  "control_id": "CTL-03",
  "model_provider": "vertex_gemini",
  "model_name": "gemini-2.5-flash",
  "prompt_version": "gcp-assess-v1.0",
  "verdict": "met",
  "retries_used": 0,
  "latency_ms": 1420,
  "input_tokens": 2840,
  "output_tokens": 215,
  "estimated_cost_usd": 0.00056
}
```
> **Strict Rule:** Raw supplier document text, prompts, and PII values are **never** emitted to Cloud Logging.
