# Supplier Risk AI Copilot on Google Cloud

**A questionnaire answer is a claim. Make it reviewable — now as a secure, multi-tenant cloud application.**

This project redesigns my local-first prototype ([Supplier_Risk_AI_Copilot](https://github.com/lkykor77/Supplier_Risk_AI_Copilot)) into a **live Google Cloud (`europe-central2`)** application for pre-engagement supplier security and privacy reviews (**ISO 27001**, **NIST CSF**, and **GDPR**).

The original version ran strictly on one laptop so confidential supplier documents would never be uploaded to consumer AI tools. This cloud version keeps that **confidentiality promise** while adding separate vendor workspaces, EU data residency, exact page citations, human sign-off before anything is final, a safe AI assistant for reviewers, automated quality tests, and strict cost controls (running inside a \$300 GCP Free Trial with `0` GPUs and scale-to-zero services).

---

## What This Project Demonstrates

| Engineering Pillar | Concrete Evidence in This Repository |
| :--- | :--- |
| **Python & Data Processing** | Modular Python services (`FastAPI`, `psycopg`, `PyMuPDF`), event-driven PDF/JSON ingestion, hybrid OCR, selective sensitive-data redaction, page-bounded chunking, and automated unit tests |
| **ML Infrastructure (Deploy, Optimize & Debug)** | Live deployment of **Google Gemma 3 4B** on private IAM Cloud Run (`europe-central2`), pluggable `ModelRouter` (Cloud Run / GKE `vLLM` / Vertex AI), plus real production debugging (fixed `8Gi` KV-cache OOM, eliminated `504` timeouts via per-control streaming, cut modeled cost `-99.9%`) |
| **Model Evaluation & Quality Gates** | Offline CI regression gate blocking merges on drops in search `Recall@3` (50 labeled pairs), exact quote verification, `insufficient_evidence` accuracy, and 20 agent scenarios — plus a **Vertex AI Gen AI Evaluation** judge adapter |
| **Generative AI & AI Agents (Google ADK)** | Grounded RAG with fail-closed citation validation, rule-based risk scoring, and a **Google ADK** reviewer agent (5 RBAC tools, read-only database role, human-in-the-loop approval before any write or email) |
| **GCP & Enterprise Security** | Multi-tenant Cloud Run portals, Cloud SQL PostgreSQL (`pgvector` + **Row-Level Security**), GCS Signed URLs, Cloud Build, Artifact Registry, Terraform (`dev`/`prod`), and 5 Architecture Decision Records (`adr/`) |

### ML Infrastructure Highlights (End-to-End Lifecycle)

| ML Infra Pillar | What Was Engineered & Verified Live |
| :--- | :--- |
| **Model Deployment** | Packaged **Google Gemma 3 4B** into a private, IAM-authenticated Cloud Run service in `europe-central2` (scales to zero when idle), behind a single `ModelRouter` that switches via config to **Vertex AI Gemini (EU)** or **GKE GPU (`vLLM`)** with zero app code changes |
| **Model Evaluation** | Automated CI quality gate blocking merges on drops in search `Recall@3` (50 labeled pairs), exact quote verification, `"insufficient evidence"` abstention, and 20 agent scenarios — paired with an online **Vertex AI Gen AI Evaluation** judge adapter |
| **Optimization** | Cut modeled cost per assessment by **99.9%** (`$37.27 → ~$0.038`) via hybrid digital/scanned OCR and scale-to-zero serving; tuned LLM memory (`12Gi`, single-slot concurrency) and output token caps (`384` JSON / `640` chat); shrank build uploads **600×** (`120 MiB → < 200 KB`) |
| **Data Processing** | Idempotent PDF/JSON pipeline with malware screening, selective sensitive-data redaction (hiding secrets/personal emails while preserving `security@` and `dpo@`), page-bounded chunking with section headings, and versioned `pgvector` re-indexing (`Recall@3: 0.12 → 0.94`) |
| **Production Debugging** | Diagnosed and resolved live cloud failures directly from Cloud Logging: an 82 MiB out-of-memory crash (`503`) on Gemma 3 4B, a 300s upload timeout (`504`) solved via per-control streaming with live `%`/ETA, Cloud Build IAM `403` errors, and a Terraform provider v6 Cloud SQL default bug |

---

## Why This Project Matters

### The Problem & Analyst Pain Points
Before a company shares data or grants access to a new vendor, security and procurement teams need clear answers to three questions: ***What security or GDPR risks does this vendor introduce? Which exact document pages support each claim? And what gaps must be fixed before signing?***

In practice, security analysts face five daily pain points:
1. **Long, inconsistent documents:** Vendors send 20–150 page security policies, scanned PDFs, and questionnaires for both annual reviews and post-incident updates.
2. **Slow manual checking:** Analysts spend hours hunting through PDFs for specific controls (admin MFA, backup restore tests, 72-hour GDPR breach notification, data processing agreements).
3. **Unreliable AI tools:** Basic LLM wrappers can invent quotes, guess when a policy is missing, or produce inconsistent risk scores that do not hold up in an audit.
4. **Confidentiality risks:** Supplier security documents expose internal infrastructure and incident plans — uploading them to consumer AI tools or leaking one vendor's files to another is a serious breach.
5. **Single-laptop limits:** A local prototype works for one person, but cannot support external vendor portals, team-wide review history, or GDPR deletion workflows.

### How This AI Tool Helps — and How Google Cloud Improves It

| Area | Original Local Prototype (`Supplier_Risk_AI_Copilot`) | Google Cloud Version (`supplier-risk-copilot-gcp`) |
| :--- | :--- | :--- |
| **Vendor Uploads** | Manual files on one laptop | Invite-only **Vendor Portal** (Cloud Run) with direct private uploads to **Cloud Storage** and automatic malware checks |
| **Data Separation** | One local folder | **4-layer tenant isolation** backed by PostgreSQL **Row-Level Security** — vendors never see other vendors' files or unapproved internal drafts |
| **Document Reading & Privacy** | Local PDF/OCR on one machine | Digital PDFs parsed in `europe-central2` (scanned pages sent to EU Document AI); automatic redaction of secrets/personal emails while keeping `security@` and `dpo@` contacts |
| **AI Model Hosting** | LM Studio on a single workstation | Private **Google Gemma 3 4B** running on Cloud Run in `europe-central2` (scales to zero when idle), with a config switch to **Vertex AI Gemini (EU)** or GPU-backed GKE for enterprise scale |
| **Human Review & AI Agent** | Single-user local review screen | **Admin Review Console** with Approve/Edit/Reject + permanent audit log, plus a read-only **Google ADK** assistant that drafts follow-up emails for human approval |
| **Quality & Reliability** | Manual local tests | Automated **GitHub Actions** quality gates on every change, managed **Cloud Build**, canary rollouts, alerts, and an instant human-only fallback switch |

---

## Live Demo: What Happens When a Supplier Uploads a Document

Using the sample 3-page supplier packet [examples/nordiccloud_security_packet_2026.pdf](examples/nordiccloud_security_packet_2026.pdf) (2.8 KB):

1. **Vendor Signs In:** The supplier logs into the **Vendor Portal** (`demo-nordiccloud-token` or `demo-balticpay-token`). Their workspace is locked strictly to their company's ID.
2. **Fast Validation & Safety Scan (< 1s):** The portal checks file type (`.pdf` / `.json`), size (≤ 25 MB), creates a private upload link, scans for malware/malicious PDF scripts, extracts the pages, redacts personal data/secrets, and indexes each page with its section heading.
3. **Control-by-Control AI Evaluation with Live Progress:** The portal evaluates 7 ISO 27001 / NIST CSF / GDPR controls one by one using the private **Google Gemma 3 4B** service in `europe-central2`. The screen shows a live `%` progress bar, each finished control's result, and the estimated time remaining. Any finding without an exact matching quote from the PDF is rejected, and missing controls are marked **`insufficient_evidence`** instead of guessed.
4. **Human Review & AI Assistant (Admin Console):**
   - Reviewers open the **Admin Review Console** to inspect the rule-based risk score (separating **confirmed gaps** from **missing evidence**), verify exact page quotes, and click **Approve**, **Edit**, or **Reject** (every change is saved in an immutable audit log).
   - Reviewers can chat with the **ADK Admin Agent** to summarize gaps or draft follow-up emails — it can only read data and suggest drafts, never send or modify records on its own.
   - Clicking **Finalize & Release Follow-Ups** locks the review and makes approved follow-up questions visible in the supplier's Vendor Portal (while keeping them hidden from every other vendor).

### Live Cloud Run Screenshots (`europe-central2`)

#### 1. Invite-Only Vendor Sign-In — Tenant-Scoped Access Gate
*Why it matters:* External suppliers cannot self-register; each login token binds strictly to one company's `tenant_id`, forming Layer 1 of our 4-layer tenant isolation so vendors can never see or probe another supplier's workspace.

![Invite-Only Vendor Sign-In on Google Cloud Run](docs/screenshots/gcp-vendor-signin.jpg)

#### 2. Vendor Portal — Isolated Upload, Malware Check & Live Per-Control Progress (`100%`)
*Why it matters:* Demonstrates direct-to-GCS tenant-prefixed uploads, automatic malware/script screening (`Scan: CLEAN`), and per-control streaming with a real `%` progress bar and ETA (eliminating 300s Cloud Run `504` timeouts on CPU inference). Only human-approved follow-up questions ever appear in the right-hand panel.

![Live Vendor Portal on Google Cloud Run](docs/screenshots/gcp-vendor-portal.png)

#### 3. Admin Review Console — Risk Band & Scoring Guide, Live Gemma 3 4B Verdicts & Exact Page Citations
*Why it matters:* Shows rule-based risk scoring separating **Confirmed Gaps** (failed/partial controls) from **Uncertainty** (missing evidence), paired with verified verbatim `[document, p. X]` quotes and mandatory **Approve / Edit / Reject / Finalize** human sign-off before any verdict is final or follow-ups are released.

![Live Admin Review Console on Google Cloud Run](docs/screenshots/gcp-admin-console.png)

#### 4. ADK Admin Agent — Grounded Risk Analysis & Human-Confirmed Follow-Up Drafting
*Why it matters:* Built with **Google ADK** on a **read-only** database role (`adk_readonly_role`) so even prompt injection inside a supplier PDF cannot alter risk records. Reviewers get cited answers and draft follow-up emails with live `%` / ETA feedback — nothing is ever sent or saved without human confirmation.

![Live ADK Admin Agent — Grounded GDPR Gap Analysis](docs/screenshots/gcp-adk-admin-agent.png)

![Live ADK Admin Agent — Follow-Up Draft & Citations](docs/screenshots/gcp-adk-admin-agent2.png)

<details>
<summary>View more Admin Console screenshots (remaining controls &amp; immutable audit log)</summary>

*Full control-by-control breakdown and the append-only `review_audit_log` recording every reviewer approval, override note, and finalization event in Cloud SQL.*

![Admin Review Console — Controls & Citations (Page 2)](docs/screenshots/gcp-admin-console-2.png)

![Admin Review Console — Audit Log & Controls (Page 3)](docs/screenshots/gcp-admin-console-3.png)

</details>

---

## Architecture Overview

```mermaid
flowchart LR
  V["Vendor Browser"] -->|"1. Sign in & upload"| VP["Cloud Run:\nvendor-portal\n(Scan, Parse & Redact)"]
  VP -.-> GCS[("Cloud Storage 🔒\neurope-central2")]
  VP -->|"2. Evaluate 1 control/req\n(Private IAM auth)"| LLM["Private Cloud Run:\nopen-llm (Gemma 3 4B)\n12Gi / scale-to-0 / europe-central2"]
  VP -.->|"Enterprise prod option"| VTX["Vertex AI (EU)\nGemini Flash + Embeddings"]
  VP -->|"3. Save findings\n(Row-Level Security)"| SQL[("Cloud SQL Postgres 16 🔒\npgvector + Audit Log")]
  R["Reviewer / Admin"] -->|"4. Review, approve\n& ask AI agent"| AC["Cloud Run:\nadmin-console"]
  AC --> SQL
  AC -->|"Private IAM"| LLM
  AC -.->|"Internal only"| ADK["Cloud Run:\nADK admin-agent\n(Read-only DB role)"]
  ADK --> SQL
```

### Enterprise Data Cloud Scale-Up Path (200 → 10,000+ Vendors)
For a 200-vendor portfolio MVP, Cloud Run + Cloud SQL (`pgvector`) keeps idle costs near zero. At enterprise scale, the architecture extends cleanly across Google's Data Cloud stack without rewriting core pipeline logic:
- **BigQuery + Looker:** Stream anonymized risk scores, control-failure trends, and LLM evaluation metrics into **BigQuery** for executive risk and model-drift dashboards in **Looker**.
- **Cloud Spanner / AlloyDB:** Upgrade from single-region Cloud SQL when global multi-region active-active tenants or >10M vector chunks require horizontal scale.
- **Apache Spark (Dataproc Serverless):** Run distributed batch re-indexing and historical document backfills when upgrading chunking or embedding models across millions of pages.
- **Compute Engine / GKE GPUs ([infra/gke-inference/](infra/gke-inference/)):** Flip `enable_gpu_node_pool = true` in Terraform to run high-throughput `vLLM` on L4 GPU nodes when sustained traffic justifies dedicated GPUs.

---

## Measured Before → After Results

> Reproduce locally in **< 1 second** (\$0 API cost): `python -m evals.benchmark_before_after`

| Metric | Before (Naive Baseline) | After (Engineered GCP Pipeline) | Improvement |
| :--- | :---: | :---: | :--- |
| **Document Search `Recall@3`** *(50 labeled `(doc, page)` pairs)* | `0.12` | **`0.94`** (`Recall@5 = 1.00`, `MRR = 0.894`) | **+82 pp** via page-bounded, section-aware chunking |
| **Cross-Tenant Leaks in Top-5** | `161` | **`0`** | **100% eliminated** via tenant filtering + Row-Level Security |
| **Exact Quote Verification** | Unchecked | **`1.00`** | Rejects missing, wrong-page, or invented quotes |
| **`insufficient_evidence` Accuracy** | Guesses on gaps | **`1.00`** | Abstains cleanly when evidence is missing |
| **ADK Admin Agent (20 test cases)** | N/A | **`20/20` (`1.00`)** | **100%** access-control & human-confirmation enforcement |
| **Modeled Cost / Assessment** *(50p, 25 controls, 30% OCR)* | \$37.27 *(always-on GPU)* | **~\$0.038** *(~4¢/vendor)* | **-99.9%** (-70% OCR cost via hybrid digital/scan routing) |

---

## Real-World Cloud & AI Challenges Overcome

All major issues hit during live Google Cloud deployment were fixed at the root cause (full 11-item postmortem in [docs/deployment-lessons-learned.md](docs/deployment-lessons-learned.md)):

| Real Issue Hit on GCP | What Caused It | How I Fixed It |
| :--- | :--- | :--- |
| **Vertex AI Gemini `404` & AI Studio `402` on Free Trial** | Late-2026 GCP Free Trial credits exclude Vertex AI Gemini, and AI Studio required prepayment in the EU | Switched via our model router to a private **Google Gemma 3 4B** service on Cloud Run in `europe-central2` (100% covered by Free Trial credits, \$0 idle, zero external API calls) |
| **Model Service Crashed (`503` Out-of-Memory)** | Running 2 parallel requests pushed Gemma 3 4B slightly over `8Gi` RAM (`8274 MiB`) | Checked Cloud Logging first, raised memory to `12Gi` with `OLLAMA_NUM_PARALLEL=1`, and added automatic retries |
| **Upload Timed Out (`504` After 5 Minutes)** | Evaluating all 7 controls sequentially inside one HTTP upload request exceeded Cloud Run's 300-second limit | Split upload confirmation (`< 1s`) from per-control evaluation (1 control per request), saving each finding immediately to Cloud SQL and showing real `%` + ETA progress |
| **Cloud Shell Docker Push Failures & 120 MiB Uploads** | Cloud Shell's local Docker push hit network resets; fresh Cloud Build lacked default IAM roles and uploaded `.terraform/` | Moved builds to managed **Google Cloud Build** in `europe-central2` ([cloudbuild.yaml](cloudbuild.yaml)), granted scoped IAM roles, and added [.gcloudignore](.gcloudignore) (**120 MiB → < 200 KB**) |
| **Cloud SQL Rejecting Micro Tier (`400`)** | Terraform's Google provider v6 defaulted Cloud SQL to the expensive `ENTERPRISE_PLUS` edition | Explicitly pinned `edition = "ENTERPRISE"` in [infra/core/main.tf](infra/core/main.tf) for `db-f1-micro` |

---

## Repository Map

| Directory | Contents |
| :--- | :--- |
| [docs/](docs/) | [scoping.md](docs/scoping.md) · [architecture-options.md](docs/architecture-options.md) · [architecture.md](docs/architecture.md) · [vendor-portal.md](docs/vendor-portal.md) · [ingestion-rag-pipeline.md](docs/ingestion-rag-pipeline.md) · [model-serving-comparison.md](docs/model-serving-comparison.md) · [assessment-pipeline.md](docs/assessment-pipeline.md) · [admin-agent.md](docs/admin-agent.md) · [security-and-privacy-review.md](docs/security-and-privacy-review.md) · [evaluation-and-observability.md](docs/evaluation-and-observability.md) · [eval-before-after-results.md](docs/eval-before-after-results.md) · [delivery-and-runbook.md](docs/delivery-and-runbook.md) · [deployment-lessons-learned.md](docs/deployment-lessons-learned.md) · [demo-script.md](docs/demo-script.md) · [interview-defense.md](docs/interview-defense.md) |
| [adr/](adr/) | [0001 Compute & Auth](adr/0001-hybrid-compute-and-auth.md) · [0002 Cloud SQL pgvector + RLS](adr/0002-cloud-sql-pgvector-with-rls.md) · [0003 Hybrid Model Serving](adr/0003-hybrid-model-serving-vertex-and-gke.md) · [0004 Event-Driven Ingestion & Hybrid OCR](adr/0004-event-driven-ingestion-and-hybrid-ocr.md) · [0005 ADK Agent on Cloud Run](adr/0005-adk-agent-on-cloud-run.md) |
| [services/](services/) | [vendor_portal/](services/vendor_portal/) · [admin_console/](services/admin_console/) · [open_llm/](services/open_llm/) (Gemma 3 4B) · [ingestion_worker/](services/ingestion_worker/) · [model_router/](services/model_router/) · [assessment_worker/](services/assessment_worker/) · [admin_agent/](services/admin_agent/) (Google ADK) · [shared/](services/shared/) |
| [infra/](infra/) | [core/](infra/core/) · [environments/dev/](infra/environments/dev/) · [environments/prod/](infra/environments/prod/) · [gke-inference/](infra/gke-inference/) · [vertex-inference/](infra/vertex-inference/) |
| [evals/](evals/) | [run_ci_eval.py](evals/run_ci_eval.py) · [benchmark_before_after.py](evals/benchmark_before_after.py) · [vertex_judge.py](evals/vertex_judge.py) · [fictional_suppliers.py](evals/datasets/fictional_suppliers.py) |

---

## Quick Local Verification (No GCP Account Needed)

```bash
# 1. Run all 23 unit tests (security, tenant isolation, citations, RBAC, kill switch & evals)
python -m unittest \
  tests.test_vendor_portal \
  tests.test_ingestion_pipeline \
  tests.test_model_router \
  tests.test_assessment_pipeline \
  tests.test_admin_agent \
  tests.test_eval_harness -v

# 2. Run the offline CI quality gate (50 search pairs + citation checks + 20 agent cases)
python -m evals.run_ci_eval

# 3. Run the Before vs. After benchmark
python -m evals.benchmark_before_after
```
