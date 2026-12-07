# Supplier Risk AI Copilot on Google Cloud

> **Live, EU-sovereign multi-component AI Engineering & Cloud Architecture showcase** — evolved from a local prototype ([Supplier_Risk_AI_Copilot](https://github.com/lkykor77/Supplier_Risk_AI_Copilot)) into a deployed **Google Cloud (`europe-central2` Warsaw)** platform built for **Cloud, AI Engineering, AI Agent (ADK), and Forward Deployed Engineer** roles.

Automates first-pass third-party security and privacy risk assessments against **ISO 27001**, **NIST CSF**, and **GDPR** while preserving strict confidentiality through **4-layer tenant isolation**, **verbatim page-level citations**, **Human-in-the-Loop (HITL) governance**, **read-only AI Agent containment**, and **strict GCP Free Trial FinOps** (\$300 / 90d credits, `0` GPUs, scale-to-zero).

---

## Live Deployment Status (`europe-central2` Warsaw)

| Component | Deployed GCP Runtime | Key Engineering Controls |
| :--- | :--- | :--- |
| **Vendor Portal** | Cloud Run (`vendor-portal`) | Invite-only tenant auth, V4 Signed URL uploads, EICAR/PDF malware hook, fast `< 1s` confirm + per-control streaming `%` & ETA |
| **Admin Review Console** | Cloud Run (`admin-console`) | Vendor risk dashboard, clickable verbatim `{doc, page, quote}` citations, Approve/Edit/Reject/Finalize + immutable audit log + grounded AI chat |
| **Sovereign Open-Weight LLM** | Private Cloud Run (`open-llm`, `12Gi`, `4 vCPU`, scale-to-0) | **Google Gemma 3 4B (`gemma3:4b`)** baked into image, private **IAM OIDC-only** invocation (`sa-vendor-portal` & `sa-admin-console`), 100% Warsaw residency, \$0 idle |
| **ADK Admin Agent** | Internal Cloud Run (`admin-agent`) | Google ADK `LlmAgent` with 5 RBAC-enforced tools, PostgreSQL `adk_readonly_role` (`SELECT`-only), mandatory human confirmation on drafts |
| **Operational & Vector Store** | Cloud SQL PostgreSQL 16 (`db-f1-micro`, `pgvector`) | Unified transactional + vector store with **`FORCE ROW LEVEL SECURITY`**, atomic GDPR Art. 17 cascading erasure, `pgaudit` enabled |
| **CI/CD & Build Pipeline** | GitHub Actions + Google Cloud Build + Artifact Registry | PR merge gate (23 unit tests + 50-pair retrieval / 20-case agent offline evals + `terraform fmt`), managed `europe-central2` Cloud Build (`.gcloudignore` < 200 KB) |

---

## End-to-End Demo: What Happens When a Supplier Uploads a Document

Use the included synthetic 3-page supplier packet [examples/nordiccloud_security_packet_2026.pdf](examples/nordiccloud_security_packet_2026.pdf) (2.8 KB):

1. **Tenant-Isolated Sign-In (Vendor Portal):** Supplier signs in (demo tokens: `demo-nordiccloud-token` or `demo-balticpay-token`). `tenant_id` is extracted exclusively from the verified token — never from URLs or request bodies.
2. **Validation, Signed URL & Malware Hook (< 1s):** File extension/MIME/size (≤ 25 MB) and path-traversal checks run before minting a tenant-prefixed GCS V4 Signed URL (`tenants/{tenant_id}/submissions/{sub_id}/...`). The malware hook verifies `%PDF-` magic bytes, EICAR signatures, and active PDF script markers (`/JavaScript`, `/OpenAction`).
3. **Hybrid Parse, Selective SDP & Page-Bounded Chunking (< 1s):** Digital pages parse locally in Warsaw via PyMuPDF (scanned pages route to Document AI `eu`). Sensitive Data Protection redacts API keys, IBANs, phone numbers, and personal emails while **preserving corporate compliance contacts (`security@`, `dpo@`)**. Chunks never cross page boundaries and inherit section headings.
4. **Per-Control Streaming Assessment with Live `%` & ETA:** To eliminate HTTP `504` timeouts on CPU inference, the portal streams **1 control per request** (`CTL-01`..`CTL-07`) to the private Warsaw **Gemma 3 4B** service (`open-llm`), showing real `%` completion (`20% → 100%`), per-control verdicts, and a live ETA computed from actual measured seconds/control. Each finding is validated for **verbatim `{document, page, quote}` citations** (failing closed to `insufficient_evidence` instead of guessing) and upserted incrementally to **Cloud SQL**.
5. **Human-in-the-Loop Review & Grounded AI Agent (Admin Console):**
   - Reviewers inspect deterministic risk scores (**`confirmed_gap_score`** separated from **`uncertainty_score`**), verify exact page quotes, and click **Approve / Edit / Reject** (every action appends to immutable `review_audit_log`).
   - Reviewers ask the **ADK Admin Agent** to summarize gaps or draft follow-up emails — it operates read-only and returns `DRAFT_PENDING_CONFIRMATION` (`sent: false`).
   - Clicking **Finalize & Release Follow-Ups** locks the assessment and flips `approved_for_vendor = TRUE` in Cloud SQL — **only then** do approved follow-up questions appear in the supplier's Vendor Portal (and remain invisible to other tenants).

### Live Cloud Run Screenshots (`europe-central2` Warsaw)

#### 1. Vendor Portal — Tenant-Isolated Upload, Malware Scan & Real-Time Per-Control Progress (`100%`)
![Live Vendor Portal on Google Cloud Run](docs/screenshots/gcp-vendor-portal.png)

#### 2. Admin Review Console — Live Gemma 3 4B Verdicts, Verbatim Page Citations, HITL Controls & Grounded ADK Agent Chat
![Live Admin Review Console on Google Cloud Run](docs/screenshots/gcp-admin-console.png)

---

## Architecture & Solution Design

```mermaid
flowchart LR
  V["Vendor Browser"] -->|"1. Auth + Upload"| VP["Cloud Run:\nvendor-portal\n(PyMuPDF + SDP + Malware Hook)"]
  VP -.-> GCS[("GCS raw-docs 🔒\neurope-central2")]
  VP -->|"2. Per-control streaming\n(IAM OIDC token)"| LLM["Private Cloud Run:\nopen-llm (Gemma 3 4B)\n12Gi / scale-to-0 / Warsaw"]
  VP -.->|"Prod Vertex toggle"| VTX["Vertex AI (europe-west4)\nGemini Flash + Embeddings"]
  VP -->|"3. Incremental upsert\n(FORCE RLS)"| SQL[("Cloud SQL Postgres 16 🔒\npgvector + RLS + Audit Log")]
  R["Reviewer / Admin"] -->|"4. Review, Finalize\n& Grounded Chat"| AC["Cloud Run:\nadmin-console"]
  AC --> SQL
  AC -->|"IAM OIDC"| LLM
  AC -.->|"Internal IAM"| ADK["Cloud Run:\nADK admin-agent\n(SELECT-only DB role)"]
  ADK --> SQL
```

### Core Architectural Tradeoffs (Documented in `adr/`)
- **4-Layer Tenant Isolation:** Verified JWT `tenant_id` claim → API `404` non-enumeration → server-minted GCS Signed URL prefix → PostgreSQL `FORCE ROW LEVEL SECURITY` (including an RLS rule hiding unapproved draft follow-ups from vendors).
- **Unified Operational + Vector Store ([ADR-0002](adr/0002-cloud-sql-pgvector-with-rls.md)):** Cloud SQL `pgvector` gives transactional consistency, RLS, and single-transaction GDPR Art. 17 erasure for ~\$10/mo vs. ~\$70+/mo always-on Vertex Vector Search — with a wire-compatible AlloyDB ScaNN upgrade path at >5,000 vendors.
- **Pluggable Hybrid Model Serving ([ADR-0003](adr/0003-hybrid-model-serving-vertex-and-gke.md)):** Single `ModelRouter` abstraction switches via config between **Warsaw sovereign open-weight (`gemma3:4b` on Cloud Run / GKE `vLLM` L4)** and **Vertex AI Gemini EU**, plus a 10-second `AI_ASSESSMENT_KILL_SWITCH=true` fallback to human-only review.
- **Deterministic Risk Scoring ([docs/assessment-pipeline.md](docs/assessment-pipeline.md)):** Never trusts LLM arithmetic for authoritative scores — computes weighted scores deterministically in Python while separating confirmed gaps from evidence uncertainty.

---

## Measured Before → After Impact

> Reproduce locally in **< 1 second** (\$0 API cost): `python -m evals.benchmark_before_after`

| Metric | Before (Naive Baseline) | After (Engineered GCP Pipeline) | Impact |
| :--- | :---: | :---: | :--- |
| **Retrieval `Recall@3`** *(50 labeled `(doc, page)` pairs)* | `0.12` | **`0.94`** (`Recall@5 = 1.00`, `MRR = 0.894`) | **+82 pp** via page-bounded, section-aware chunking |
| **Cross-Tenant Leaks in Top-5** | `161` | **`0`** | **100% eliminated** via mandatory `tenant_id` filter + RLS |
| **Verbatim Citation Groundedness** | Unchecked | **`1.00`** | Rejects missing, wrong-page, or fabricated quotes |
| **`insufficient_evidence` Abstention** | Guesses on gaps | **`1.00`** | Short-circuits instead of hallucinating |
| **ADK Admin Agent (20 scripted cases)** | N/A | **`20/20` (`1.00`)** | **100%** RBAC enforcement + **100%** human-confirmation gate |
| **Modeled Cost / Assessment** *(50p, 25 controls, 30% OCR)* | \$37.27 *(always-on L4)* | **~\$0.038** *(~4¢/vendor)* | **-99.9%** (-70% OCR via hybrid PyMuPDF / Document AI EU) |

---

## Real-World Cloud & AI Engineering Challenges Overcome

Every major production issue encountered during the live GCP rollout was fixed at the root cause (full 11-item postmortem in [docs/deployment-lessons-learned.md](docs/deployment-lessons-learned.md)):

| Challenge Hit in Live GCP | Root Cause | Engineering Fix |
| :--- | :--- | :--- |
| **Vertex AI Gemini `404` & AI Studio `402` on Free Trial** | Late-2026 GCP policy excludes \$300 Free Trial credits from Vertex Gemini; AI Studio required EU prepayment | Pivoted cleanly via `ModelRouter` to private IAM-authenticated **Google Gemma 3 4B** on Cloud Run (`europe-central2`, 100% Free Trial covered, 100% Warsaw residency, \$0 idle) |
| **Cloud Run `open-llm` `503` OOM (`8274 > 8192 MiB`)** | `OLLAMA_NUM_PARALLEL=2` doubled Gemma 3 4B KV-cache RAM, exceeding `8Gi` by 82 MiB | Verified via Cloud Logging (no guessing); tuned to `12Gi` RAM + `OLLAMA_NUM_PARALLEL=1` + transient `503` backoff retries |
| **Synchronous 7-Control `504 Gateway Timeout` (> 300s)** | Running 7 sequential CPU LLM calls in one HTTP handler exceeded Cloud Run's 300s timeout and hid progress | Refactored into `< 1s` `/confirm` + per-control streaming endpoint (`/assessments/{id}/controls/{0..6}`), incremental Cloud SQL upserts, `max_output_tokens=384`, and a real `%` + ETA progress bar |
| **Cloud Shell `docker push` Resets & Cloud Build `403` + 120 MiB Bloat** | Local Cloud Shell `dockerd` hit `connection refused`; fresh-project Cloud Build SA lacked GCS/AR/Logging IAM and uploaded `.terraform/` | Switched to managed `europe-central2` **Cloud Build** ([cloudbuild.yaml](cloudbuild.yaml)), granted scoped Cloud Build SA IAM, and added [.gcloudignore](.gcloudignore) (**120 MiB → < 200 KB**) |
| **Cloud SQL `400 Invalid Tier (db-f1-micro)`** | Terraform `google` provider v6 changed default Cloud SQL edition to expensive `ENTERPRISE_PLUS` | Explicitly pinned `edition = "ENTERPRISE"` in [infra/core/main.tf](infra/core/main.tf) |

---

## Repository Map

| Directory | Contents |
| :--- | :--- |
| [docs/](docs/) | [scoping.md](docs/scoping.md) · [architecture-options.md](docs/architecture-options.md) · [architecture.md](docs/architecture.md) · [vendor-portal.md](docs/vendor-portal.md) · [ingestion-rag-pipeline.md](docs/ingestion-rag-pipeline.md) · [model-serving-comparison.md](docs/model-serving-comparison.md) · [assessment-pipeline.md](docs/assessment-pipeline.md) · [admin-agent.md](docs/admin-agent.md) · [security-and-privacy-review.md](docs/security-and-privacy-review.md) · [evaluation-and-observability.md](docs/evaluation-and-observability.md) · [eval-before-after-results.md](docs/eval-before-after-results.md) · [delivery-and-runbook.md](docs/delivery-and-runbook.md) · [deployment-lessons-learned.md](docs/deployment-lessons-learned.md) · [demo-script.md](docs/demo-script.md) · [interview-defense.md](docs/interview-defense.md) |
| [adr/](adr/) | [0001 Compute & Auth](adr/0001-hybrid-compute-and-auth.md) · [0002 Cloud SQL pgvector + RLS](adr/0002-cloud-sql-pgvector-with-rls.md) · [0003 Hybrid Model Serving](adr/0003-hybrid-model-serving-vertex-and-gke.md) · [0004 Event-Driven Ingestion & Hybrid OCR](adr/0004-event-driven-ingestion-and-hybrid-ocr.md) · [0005 ADK Agent on Cloud Run](adr/0005-adk-agent-on-cloud-run.md) |
| [services/](services/) | [vendor_portal/](services/vendor_portal/) · [admin_console/](services/admin_console/) · [open_llm/](services/open_llm/) (Gemma 3 4B) · [ingestion_worker/](services/ingestion_worker/) · [model_router/](services/model_router/) · [assessment_worker/](services/assessment_worker/) · [admin_agent/](services/admin_agent/) (Google ADK) · [shared/](services/shared/) (Cloud SQL & live LLM adapters) |
| [infra/](infra/) | [core/](infra/core/) · [environments/dev/](infra/environments/dev/) · [environments/prod/](infra/environments/prod/) · [gke-inference/](infra/gke-inference/) · [vertex-inference/](infra/vertex-inference/) |
| [evals/](evals/) | [run_ci_eval.py](evals/run_ci_eval.py) · [benchmark_before_after.py](evals/benchmark_before_after.py) · [vertex_judge.py](evals/vertex_judge.py) · [fictional_suppliers.py](evals/datasets/fictional_suppliers.py) |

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
