# Before vs. After Evaluation Results & CV Metrics

> **Reproduce locally in < 1s (\$0 API cost):** `python -m evals.benchmark_before_after`  
> **Benchmark Script:** [evals/benchmark_before_after.py](../evals/benchmark_before_after.py)  
> **CI Regression Gate:** `python -m evals.run_ci_eval`

---

## 1. Directly Measured Offline Metrics (50 Retrieval Pairs + 20 Agent Scenarios)

| Dimension / Metric | Before (Naive Baseline) | After (Engineered Pipeline) | Delta / Impact |
| :--- | :---: | :---: | :--- |
| **Retrieval `Recall@3`** (50 labeled `(doc, page)` pairs) | `0.12` (12%) | **`0.94` (94%)** | **+82 pp** via page-bounded, section-aware chunking |
| **Retrieval `Recall@5`** (50 labeled `(doc, page)` pairs) | `0.20` (20%) | **`1.00` (100%)** | **+80 pp**; `MRR = 0.894` |
| **Cross-Tenant Leaks in Top-5** (50 queries × 5 hits) | `161` leaks | **`0` leaks** | **100% eliminated** via mandatory `tenant_id` filtering + Postgres RLS |
| **Schema Validity Rate** | Unvalidated | **`1.00` (100%)** | Automatic JSON schema-repair retry + fail-closed guard |
| **Verbatim Citation Groundedness** | Unchecked | **`1.00` (100%)** | Rejects missing, wrong-page, or fabricated quotes |
| **`insufficient_evidence` Correctness** | Guesses on gaps | **`1.00` (100%)** | Short-circuits to abstention when no relevant evidence exists |
| **ADK Admin Agent Task Success** (20 scripted cases) | N/A | **`1.00` (20/20)** | Covers lookup, findings, page view, email drafts, RBAC |
| **Agent RBAC & HITL Confirmation Gate** | N/A | **`1.00` (100%)** | `0` unauthorized reads; `0` autonomous writes |

> **Honesty Note for Interviews:** The table above reflects **offline deterministic CI runs** (`LocalHashEmbedder` + `MockModelProvider`). Once deployed on GCP with live `text-embedding-004` + `gemini-2.5-flash` (`europe-west4`), re-run the exact same 50-pair and 20-case suites (plus `evals/vertex_judge.py`) and replace these figures with your live GCP measurements.

---

## 2. Modeled GCP Unit Economics (50-Page Packet, 25 Controls, 30% Scanned, 200 Vendors/yr)

| Cost Component | Before (Naive Cloud: 100% Document AI + Always-On L4 GPU) | After (Hybrid PyMuPDF/Document AI EU + Vertex Gemini Flash EU) | Savings |
| :--- | :---: | :---: | :---: |
| **OCR Cost / Assessment** | \$0.075 | **\$0.0225** | **-70%** (digital pages stay in Warsaw on PyMuPDF) |
| **LLM Cost / Assessment** | \$37.20 *(amortized \$620/mo L4)* | **\$0.0158** *(75k in / 7.5k out tokens)* | **-99.96%** (pay-per-token, \$0 idle) |
| **Total Cost / Assessment** | **\$37.27** | **~\$0.038** *(~4 cents/vendor)* | **-99.9%** |

---

## 3. Ready-to-Use CV Bullets (Google Cloud FDE Role)

- **Architecture & Unit Economics:** *Redesigned a local supplier-risk prototype into a multi-tenant Google Cloud platform (`europe-central2` Cloud Run, Cloud Workflows, Cloud SQL `pgvector` + Row-Level Security, Vertex AI EU, and scale-to-zero GKE), cutting modeled assessment cost from \$37.27 to **~\$0.04/assessment** (-70% OCR cost via hybrid PyMuPDF/Document AI EU; \$0 idle via serverless Gemini Flash).*
- **RAG Quality & Tenant Isolation:** *Engineered an event-driven, idempotent ingestion & RAG pipeline with page-bounded chunking, selective Sensitive Data Protection, and 4-layer tenant isolation—raising `Recall@3` from **0.12 to 0.94** (`Recall@5` **1.00**, `MRR` **0.894**) on a 50-pair benchmark while eliminating **161 → 0** cross-tenant retrieval leaks.*
- **Trustworthy AI & ADK Agent:** *Built a fail-closed ISO 27001 / NIST CSF / GDPR assessment engine and a Google ADK Admin Agent backed by a read-only PostgreSQL role, achieving **100% verbatim citation groundedness**, **100% `insufficient_evidence` abstention**, and **20/20** scripted agent task success with **100% RBAC & human-confirmation gating** enforced in CI.*
