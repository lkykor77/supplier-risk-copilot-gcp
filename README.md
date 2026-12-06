# Supplier Risk AI Copilot on Google Cloud

> **Production-grade, EU-resident Google Cloud redesign** of [Supplier_Risk_AI_Copilot](https://github.com/lkykor77/Supplier_Risk_AI_Copilot) — built as a Google Cloud Forward Deployed Engineer (FDE) portfolio architecture.

Automates first-pass third-party security and privacy risk assessments against **ISO 27001**, **NIST CSF**, and **GDPR** while enforcing **4-layer tenant isolation**, **EU data residency (`europe-central2` Warsaw primary)**, **verbatim page-level citations**, **Human-in-the-Loop (HITL) governance**, and **strict GCP Free Trial FinOps** (\$300 / 90d credits, `0` GPUs, ≤ 8 vCPUs/region).

---

## Measured Before → After Impact

> Reproduce locally in **< 1 second** (\$0 API cost): `python -m evals.benchmark_before_after`

| Metric | Before (Naive Baseline) | After (Engineered GCP Pipeline) | Impact |
| :--- | :---: | :---: | :--- |
| **Retrieval `Recall@3`** *(50 labeled `(doc, page)` pairs)* | `0.12` | **`0.94`** (`Recall@5 = 1.00`, `MRR = 0.894`) | **+82 pp** via page-bounded, section-aware chunking |
| **Cross-Tenant Leaks in Top-5** | `161` | **`0`** | **100% eliminated** (JWT claim + API + GCS prefix + Postgres RLS) |
| **Verbatim Citation Groundedness** | Unchecked | **`1.00`** | Rejects missing, wrong-page, or fabricated quotes |
| **`insufficient_evidence` Abstention** | Guesses on gaps | **`1.00`** | Short-circuits instead of hallucinating |
| **ADK Admin Agent (20 scripted cases)** | N/A | **`20/20` (`1.00`)** | **100%** RBAC enforcement + **100%** human-confirmation gate |
| **Modeled Cost / Assessment** *(50p, 25 controls, 30% OCR)* | \$37.27 *(always-on L4)* | **~\$0.038** *(~4¢/vendor)* | **-99.9%** (-70% OCR via hybrid PyMuPDF / Document AI EU) |

*(Offline CI figures above use deterministic local embeddings/mocks; online Vertex AI Gen AI Evaluation Service judge adapter is included in [evals/vertex_judge.py](evals/vertex_judge.py).)*

---

## System Architecture

```mermaid
flowchart LR
  V["Vendor Browser"] -->|"1. JWT + V4 Signed URL"| VP["Cloud Run:\nvendor-portal"]
  VP -.-> GCS[("GCS raw-docs 🔒\neurope-central2")]
  V -->|"Direct PUT"| GCS
  GCS -->|"2. Eventarc + Pub/Sub\n(+ DLQ)"| WF["Cloud Workflows"]
  WF -->|"3. Parse / Hybrid OCR\n+ SDP Redact"| ING["Cloud Run Job:\ningestion-worker"]
  ING -.->|"Scanned pages"| DOCAI["Document AI (eu)"]
  ING -->|"4. Embed"| VTX["Vertex AI (europe-west4)\nGemini Flash + Embeddings"]
  ING -->|"5. Versioned pgvector"| SQL[("Cloud SQL Postgres 16 🔒\npgvector + FORCE RLS")]
  WF -->|"6. Model Router\n+ Citation Validator"| ASM["Cloud Run Job:\nassessment-worker"]
  ASM --> SQL
  ASM -->|"Default ($0 idle)"| VTX
  ASM -.->|"Open-weight toggle"| GKE["Zonal GKE (scale-to-0)\nWarsaw CPU 2B-3B\n(Prod: vLLM L4 GPU)"]
  R["Reviewer / Admin"] -->|"7. Browse & Chat"| AC["Cloud Run:\nadmin-console"]
  AC -->|"IAM internal"| ADK["Cloud Run:\nADK admin-agent"]
  ADK -->|"SELECT-only DB role"| SQL
  ADK --> VTX
  AC -->|"8. Approve + Audit Log"| SQL
```

---

## Repository Map

| Directory | Contents |
| :--- | :--- |
| [docs/](docs/) | [scoping.md](docs/scoping.md) · [architecture-options.md](docs/architecture-options.md) · [architecture.md](docs/architecture.md) · [vendor-portal.md](docs/vendor-portal.md) · [ingestion-rag-pipeline.md](docs/ingestion-rag-pipeline.md) · [model-serving-comparison.md](docs/model-serving-comparison.md) · [assessment-pipeline.md](docs/assessment-pipeline.md) · [admin-agent.md](docs/admin-agent.md) · [security-and-privacy-review.md](docs/security-and-privacy-review.md) · [evaluation-and-observability.md](docs/evaluation-and-observability.md) · [eval-before-after-results.md](docs/eval-before-after-results.md) · [delivery-and-runbook.md](docs/delivery-and-runbook.md) · [demo-script.md](docs/demo-script.md) · [interview-defense.md](docs/interview-defense.md) |
| [adr/](adr/) | 5 Architecture Decision Records: [0001 Compute & Auth](adr/0001-hybrid-compute-and-auth.md) · [0002 Cloud SQL pgvector + RLS](adr/0002-cloud-sql-pgvector-with-rls.md) · [0003 Hybrid Model Serving](adr/0003-hybrid-model-serving-vertex-and-gke.md) · [0004 Event-Driven Ingestion & Hybrid OCR](adr/0004-event-driven-ingestion-and-hybrid-ocr.md) · [0005 ADK Agent on Cloud Run](adr/0005-adk-agent-on-cloud-run.md) |
| [services/](services/) | [vendor_portal/](services/vendor_portal/) (FastAPI + RLS schema + Signed URLs + malware hook + UI) · [ingestion_worker/](services/ingestion_worker/) (Hybrid OCR + SDP + page-aware chunker + Cloud Workflows YAML) · [model_router/](services/model_router/) (Vertex Gemini / GKE vLLM & Ollama / Model Garden) · [assessment_worker/](services/assessment_worker/) (ISO/NIST/GDPR controls + verbatim citation validator + deterministic scoring + HITL audit log + kill switch) · [admin_agent/](services/admin_agent/) (Google ADK `LlmAgent` + 5 RBAC tools) |
| [infra/](infra/) | [core/](infra/core/) (reusable Terraform module) · [environments/dev/](infra/environments/dev/) (Free Trial safe) · [environments/prod/](infra/environments/prod/) (HA + GPU-ready) · [gke-inference/](infra/gke-inference/) (`vLLM` L4 GPU + Free-Trial CPU K8s manifests) · [vertex-inference/](infra/vertex-inference/) |
| [evals/](evals/) | [run_ci_eval.py](evals/run_ci_eval.py) (CI merge gate) · [benchmark_before_after.py](evals/benchmark_before_after.py) · [vertex_judge.py](evals/vertex_judge.py) · [fictional_suppliers.py](evals/datasets/fictional_suppliers.py) (50 retrieval pairs + 20 agent scenarios) |
| [.github/workflows/](.github/workflows/) | [ci-cd.yml](.github/workflows/ci-cd.yml) — Keyless WIF CI/CD with unit tests, offline eval gate, Artifact Registry builds, and 10% canary Cloud Run rollouts |

---

## Quick Local Verification (Zero GCP Credentials Needed)

```bash
# 1. Run all 23 cloud-service, security, RBAC, kill-switch & eval-gate unit tests
python -m unittest \
  tests.test_vendor_portal \
  tests.test_ingestion_pipeline \
  tests.test_model_router \
  tests.test_assessment_pipeline \
  tests.test_admin_agent \
  tests.test_eval_harness -v

# 2. Run the offline CI regression gate (50 retrieval pairs + grounding + 20 agent cases)
python -m evals.run_ci_eval

# 3. Run the Before vs. After benchmark
python -m evals.benchmark_before_after
```
