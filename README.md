# Supplier Risk AI Copilot on Google Cloud

**A questionnaire answer is a claim. Make it reviewable — now at multi-tenant, EU-sovereign cloud scale.**

A **Cloud, AI Engineering & AI Agent (ADK) portfolio project** that redesigns my local-first prototype ([Supplier_Risk_AI_Copilot](https://github.com/lkykor77/Supplier_Risk_AI_Copilot)) into a **live-deployed, production-grade Google Cloud (`europe-central2` Warsaw)** platform for pre-engagement third-party information security and privacy risk assessment (**ISO 27001**, **NIST CSF**, and **GDPR**).

The original prototype ran strictly on a single laptop (LM Studio + local files) so confidential supplier security policies would never be uploaded to consumer SaaS AI tools. This project keeps that **confidential-documents promise** while solving multi-tenant isolation, EU data residency, traceable RAG citations, Human-in-the-Loop (HITL) governance, read-only AI Agent containment, automated CI evaluation gates, and strict FinOps (\$300 GCP Free Trial, `0` GPUs, scale-to-zero).

---

## What This Project Demonstrates

| Engineering Capability | Concrete Evidence in This Repository |
| :--- | :--- |
| **Cloud & Distributed Systems Architecture** | Multi-component GCP deployment in `europe-central2` (Warsaw): separate Cloud Run services (`vendor-portal`, `admin-console`, `admin-agent`, private `open-llm`), Cloud SQL PostgreSQL 16 (`pgvector`), GCS, Cloud Workflows, Pub/Sub DLQ, Terraform (`dev`/`prod`), and 5 ADRs |
| **Confidential Multi-Tenant Security** | 4-layer tenant isolation (verified JWT `tenant_id` → API `404` non-enumeration → tenant-prefixed GCS V4 Signed URLs → PostgreSQL `FORCE ROW LEVEL SECURITY`), EICAR/PDF malware scan hook, selective Sensitive Data Protection, and STRIDE + OWASP LLM threat model |
| **Trustworthy RAG & AI Engineering** | Page-bounded, section-aware chunking (`Recall@3: 0.12 → 0.94`), verbatim `{document, page, quote}` citation verification (fail-closed retries), `insufficient_evidence` short-circuiting, deterministic risk scoring, and pluggable `ModelRouter` (Warsaw **Google Gemma 3 4B** + Vertex AI EU) |
| **Safe Enterprise AI Agents (Google ADK)** | Admin Agent built with **Google Agent Development Kit** exposing 5 RBAC-enforced tools backed by a `SELECT`-only PostgreSQL role (`adk_readonly_role`) — immune to prompt-injected DB writes and gated by mandatory human confirmation on drafts |
| **Evaluation, CI/CD & Production Operations** | Offline CI regression gate (50 labeled retrieval pairs + 20 scripted agent scenarios + 23 unit tests + `terraform fmt`), managed `europe-central2` Cloud Build, 10% canary rollouts, 10-second `AI_ASSESSMENT_KILL_SWITCH`, SLOs, and an 11-item live deployment postmortem |

---

## Why This Project Matters

### The Business Problem & Analyst Pain Points
Before sharing sensitive data, granting production access, or depending on a new vendor, security and procurement teams must answer: ***What information security and GDPR risk does this supplier introduce, what exact evidence supports each claim, and what gaps must be resolved before signing?***

In practice, Third-Party Risk Management (TPRM) teams hit five recurring pain points:
1. **Fragmented, lengthy evidence:** Suppliers submit inconsistent 20–150 page PDFs, scanned SOC 2 / policy packs, and ad-hoc questionnaires across annual reviews and post-incident updates.
2. **Manual citation hunting:** Analysts spend hours hunting through PDFs to verify basic controls (MFA, backup restore tests, 72-hour GDPR Art. 33 breach SLAs, Art. 28 DPAs).
3. **Unverifiable AI hallucinations:** Naive LLM wrappers invent quotes, guess on missing controls instead of abstaining, and produce nondeterministic risk scores that fail security audits.
4. **Confidentiality & cross-tenant risk:** Supplier security policies expose internal architecture and incident procedures — uploading them to consumer AI tools or leaking one vendor's packet to another is a legal and GDPR breach.
5. **Single-laptop bottlenecks:** Running a local model on one analyst's machine cannot support external supplier portals, multi-reviewer audit trails, GDPR Art. 17 erasure, or organizational scale.

### How This AI Tool Helps — and How Google Cloud Upgrades the Original Prototype

| Dimension | Original Local Prototype (`Supplier_Risk_AI_Copilot`) | Google Cloud Redesign (`supplier-risk-copilot-gcp`) |
| :--- | :--- | :--- |
| **Vendor Intake** | Manual local file drop on one analyst's laptop | Invite-only **Cloud Run Vendor Portal** with tenant-prefixed **GCS V4 Signed URLs** & malware/EICAR scan hook |
| **Tenant & Data Isolation** | Single-user local directory | **4-layer isolation** culminating in **Cloud SQL PostgreSQL 16 `FORCE ROW LEVEL SECURITY`** (including hiding unapproved drafts from vendors) |
| **OCR, Privacy & RAG** | Local PDFKit/OCR + local embeddings | **Hybrid OCR** (PyMuPDF in Warsaw + Document AI `eu` for scans), **Selective SDP** (redacts secrets/personal emails while keeping `security@` & `dpo@`), blue/green versioned **`pgvector`** |
| **Model Serving & Sovereignty** | LM Studio on a single workstation | Pluggable **`ModelRouter`**: live private IAM-authenticated **Google Gemma 3 4B** on Cloud Run (`europe-central2`, `12Gi`, scale-to-0 \$0 idle) + **Vertex AI Gemini EU** / GKE `vLLM` L4 GPU for enterprise `prod` |
| **Human Review & AI Agent** | Single-user local review UI | **Admin Review Console** (Approve/Edit/Reject/Finalize + immutable `review_audit_log`) + **Google ADK Admin Agent** (`SELECT`-only DB role + human-confirmed follow-up drafts) |
| **Reliability & Governance** | Manual local test runs | **GitHub Actions CI/CD** blocking merges on retrieval/citation/RBAC regressions, managed **Cloud Build**, **10% canary rollouts**, **DLQ alerts**, and a 10-second **AI Kill Switch** |

---

## Live Deployment Status (`europe-central2` Warsaw)

| Component | Deployed GCP Runtime | Key Controls |
| :--- | :--- | :--- |
| **Vendor Portal** | Cloud Run (`vendor-portal`) | Invite-only auth, V4 Signed URLs, malware hook, `< 1s` confirm + per-control streaming `%` & ETA |
| **Admin Review Console** | Cloud Run (`admin-console`) | Risk dashboard (`confirmed_gap_score` vs. `uncertainty_score`), verbatim page citations, HITL approval, audit log & grounded chat |
| **Sovereign Open-Weight LLM** | Private Cloud Run (`open-llm`, `12Gi`, `4 vCPU`, scale-to-0) | **Google Gemma 3 4B (`gemma3:4b`)** baked into container, private **IAM OIDC-only** auth, 100% Warsaw residency, \$0 idle |
| **ADK Admin Agent** | Internal Cloud Run (`admin-agent`) | Google ADK `LlmAgent` + 5 RBAC tools + `adk_readonly_role` (`SELECT`-only) |
| **Operational & Vector Store** | Cloud SQL PostgreSQL 16 (`db-f1-micro`, `pgvector`) | Unified DB + vector store with `FORCE ROW LEVEL SECURITY`, `pgaudit`, atomic GDPR Art. 17 erasure |
| **CI/CD & Build Pipeline** | GitHub Actions + Cloud Build + Artifact Registry | Offline eval merge gate, managed `europe-central2` Cloud Build (`.gcloudignore` < 200 KB) |

---

## End-to-End Demo: What Happens When a Supplier Uploads a Document

Using the synthetic 3-page supplier packet [examples/nordiccloud_security_packet_2026.pdf](examples/nordiccloud_security_packet_2026.pdf) (2.8 KB):

1. **Tenant-Isolated Sign-In (Vendor Portal):** Supplier signs in (`demo-nordiccloud-token` or `demo-balticpay-token`). `tenant_id` comes strictly from the verified token — never from URLs or request bodies.
2. **Validation, Signed URL & Malware Hook (< 1s):** Allowlist checks (`.pdf`/`.json`, ≤ 25 MB, no path traversal) run before minting a tenant-prefixed GCS V4 Signed URL. The malware hook checks `%PDF-` magic bytes, EICAR signatures, and active PDF scripts (`/JavaScript`, `/OpenAction`).
3. **Parse, Selective SDP & Page-Bounded Chunking (< 1s):** PyMuPDF extracts pages in Warsaw (scanned pages route to Document AI `eu`). Selective SDP redacts API keys, IBANs, phone numbers, and personal emails while **preserving `security@` and `dpo@`**. Chunks stay single-page and inherit section headings.
4. **Per-Control Streaming Assessment with Live `%` & ETA:** To eliminate HTTP `504` timeouts on CPU inference, the portal streams **1 control per request** (`CTL-01`..`CTL-07`) to the private Warsaw **Gemma 3 4B** service (`open-llm`), updating a real `%` progress bar (`20% → 100%`) and measured ETA. Every verdict is checked for **verbatim `{document, page, quote}` citations** (failing closed to `insufficient_evidence` instead of guessing) and upserted incrementally into **Cloud SQL**.
5. **HITL Review, Grounded ADK Agent & Follow-Up Release (Admin Console):**
   - Reviewers inspect deterministic risk scores, verify exact verbatim page quotes, and **Approve / Edit / Reject** (each action appends to immutable `review_audit_log`).
   - Reviewers ask the **ADK Admin Agent** to summarize GDPR gaps or draft follow-up emails — it operates read-only and returns `DRAFT_PENDING_CONFIRMATION` (`sent: false`).
   - Clicking **Finalize & Release Follow-Ups** locks the assessment and sets `approved_for_vendor = TRUE` in Cloud SQL — **only then** do approved follow-ups appear in the supplier's Vendor Portal (and stay invisible to every other vendor).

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
| **Vertex AI Gemini `404` & AI Studio `402` on Free Trial** | Late-2026 GCP policy excludes \$300 Free Trial credits from Vertex Gemini; AI Studio required EU prepayment | Pivoted via `ModelRouter` to private IAM-authenticated **Google Gemma 3 4B** on Cloud Run (`europe-central2`, 100% Free Trial covered, 100% Warsaw residency, \$0 idle) |
| **Cloud Run `open-llm` `503` OOM (`8274 > 8192 MiB`)** | `OLLAMA_NUM_PARALLEL=2` doubled Gemma 3 4B KV-cache RAM, exceeding `8Gi` by 82 MiB | Verified via Cloud Logging; tuned to `12Gi` RAM + `OLLAMA_NUM_PARALLEL=1` + transient `503` backoff retries |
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
