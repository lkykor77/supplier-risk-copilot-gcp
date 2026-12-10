# Supplier Risk AI Copilot on Google Cloud

**A questionnaire answer is a claim. Make it reviewable — as a multi-tenant cloud application.**

This project redesigns my local-first prototype ([Supplier_Risk_AI_Copilot](https://github.com/lkykor77/Supplier_Risk_AI_Copilot), archived in [legacy/](legacy/)) into a **Google Cloud (`europe-central2`)** application for pre-engagement supplier security and privacy reviews (**ISO 27001**, **NIST CSF**, and **GDPR**).

The original version ran strictly on one laptop so confidential supplier documents would never be uploaded to consumer AI tools. This redesign preserves that confidentiality posture while adding separate vendor workspaces, database-enforced tenant isolation (**PostgreSQL Row-Level Security**), exact page citations, human sign-off before anything is final, a read-only AI reviewer assistant, and reproducible Terraform infrastructure — all running inside an un-upgraded **\$300 GCP Free Trial** (`0` GPUs, scale-to-zero).

> *Built with AI coding agents; architecture decisions, live GCP deployment, debugging, and verification by me.*

---

## Why This Project Matters

Before sharing data or granting access to a new supplier, security and procurement teams need to answer three questions: ***What security or GDPR risks does this supplier introduce? Which exact document pages support each claim? And what gaps must be resolved before signing?***

- **Pain points solved:** Long, inconsistent 20–150 page PDFs; slow manual citation hunting across controls (MFA, backup restore tests, 72-hour GDPR Art. 33 breach SLAs, Art. 28 DPAs); unverified LLM hallucinations and inconsistent scores; cross-tenant data-leakage risk; and the inability of a single-laptop LM Studio setup to support external vendor portals, team audit logs, or GDPR erasure.
- **How Google Cloud improves the original prototype:** Replaces manual local files with an invite-only **Cloud Run Vendor Portal** and tenant-prefixed **Cloud Storage** uploads; enforces isolation at the database layer via **Cloud SQL PostgreSQL 16 `FORCE ROW LEVEL SECURITY`**; runs a private IAM-authenticated **Google Gemma 3 4B** service in `europe-central2` (with a config switch to **Vertex AI Gemini EU** or GKE GPU `vLLM` for paid enterprise `prod`); and adds an **Admin Review Console**, immutable `review_audit_log`, **Google ADK** tool definitions, and CI quality gates.

---

## Architecture: Live Demo Path vs. Target Production Design

To stay within Free Trial constraints and make interactive live demos fast to inspect, the repository clearly separates what runs live in `dev` today from the asynchronous production target:

- **Live `dev` demo path (deployed on Cloud Run in `europe-central2` today):** `vendor-portal` runs file-type validation + basic PDF heuristics, parses PDFs with PyMuPDF, applies selective sensitive-data redaction, and streams **1 control per HTTP request** (`CTL-01`..`CTL-07`) to our private `open-llm` Cloud Run service (**Google Gemma 3 4B**, `12Gi`, `4 vCPU`, IAM OIDC-only auth), saving each finding incrementally to **Cloud SQL (`pgvector` + RLS)**. `admin-console` enforces server-side reviewer authentication (`ADMIN_AUTH_MODE=demo` Bearer token verification + scoped RBAC in `dev`, with `identity_platform` and `enable_iap_lb = true` IAP modes wired in Terraform for `prod`), derives `reviewer_id` strictly from the verified token for the immutable audit log, and invokes the private IAM-authenticated **`admin-agent`** service with an OIDC ID token and verified reviewer identity (`admin-agent` runs the 5 RBAC-checked tools against Cloud SQL via the `SELECT`-only `adk_readonly_role`).
- **Target production design ([ADR-0004](adr/0004-event-driven-ingestion-and-hybrid-ocr.md), [ADR-0005](adr/0005-adk-agent-on-cloud-run.md)):** Decoupled event-driven ingestion (`GCS OBJECT_FINALIZE → Eventarc/Pub/Sub (+ DLQ) → Cloud Workflows → Cloud Run Jobs` for `ingestion-worker` and `assessment-worker`, with untrusted PDF parsing isolated inside `ingestion-worker`, a real AV scanner such as **ClamAV on Cloud Run** before indexing, and Document AI `eu` for scanned pages) plus native Google ADK `LlmAgent` + `Runner` on Vertex AI Gemini EU (paid billing tier).

```mermaid
flowchart LR
  V["Vendor Browser"] -->|"1. Sign in & upload"| VP["Cloud Run:\nvendor-portal\n(Validate, Parse & Redact)"]
  VP -.-> GCS[("Cloud Storage 🔒\neurope-central2")]
  VP -->|"2. 1 control/request\n(Private IAM OIDC)"| LLM["Private Cloud Run:\nopen-llm (Gemma 3 4B)\n12Gi / scale-to-0 / europe-central2"]
  VP -.->|"Prod target (ADR-0003)"| VTX["Vertex AI (EU)\nGemini Flash + Embeddings"]
  VP -->|"3. Incremental upsert\n(FORCE RLS)"| SQL[("Cloud SQL Postgres 16 🔒\npgvector + Audit Log")]
  R["Reviewer / Admin"] -->|"4. Review, approve\n& ask agent"| AC["Cloud Run:\nadmin-console"]
  AC --> SQL
  AC -->|"Private IAM OIDC\n+ reviewer identity"| ADK["Cloud Run:\nadmin-agent\n(5 RBAC tools,\nSELECT-only DB role)"]
  ADK --> SQL
  ADK -->|"Private IAM OIDC"| LLM
```

---

## Live Demo: What Happens When a Supplier Uploads a Document

Using the synthetic 3-page supplier packet [examples/nordiccloud_security_packet_2026.pdf](examples/nordiccloud_security_packet_2026.pdf) (2.8 KB):

1. **Invite-Only Vendor Sign-In:** Supplier signs in with a tenant-scoped Bearer token (Identity Platform JWT in `prod`, or a rotated private token in `dev`). `tenant_id` is read strictly from the verified token — never from URLs or request bodies. **Access control note:** Live Cloud Run services are kept **private behind GCP IAM** (no `allUsers` public invoker, and static demo tokens are disabled automatically when `K_SERVICE` is present) so no one on the public internet can upload files or trigger inference on Free Trial credits. Live walkthroughs are shown via the screenshots below or opened privately via `gcloud run services proxy`.
2. **File-Type Validation, Basic PDF Heuristics & Fast Parse (< 1s):** Checks file type (`.pdf`/`.json`), magic bytes (`%PDF-` / valid UTF-8 JSON), and size (≤ 25 MB), mints a tenant-prefixed GCS Signed URL, tests the quarantine path (EICAR + `/JavaScript`/`/JS`/`/Launch`, while flagging benign `/OpenAction` PDFs for review instead of rejecting them), parses pages via PyMuPDF (in `prod`, untrusted PDF parsing runs inside the isolated `ingestion-worker` behind a planned **ClamAV on Cloud Run** AV scanner), redacts secrets/personal emails while preserving `security@` and `dpo@`, and chunks pages without crossing page boundaries.
3. **Control-by-Control Evaluation with Live `%` & ETA:** Evaluates 7 ISO 27001 / NIST CSF / GDPR controls one per request against private **Gemma 3 4B**, rejecting any finding without a verbatim matching quote from the PDF and marking missing controls `insufficient_evidence` instead of guessing.
4. **Human Review, Audit Log & Grounded Assistant (Admin Console):** Reviewers see rule-based scores separating **Confirmed Gaps** from **Uncertainty**, verify exact page quotes, **Approve / Edit / Reject** (logged to immutable `review_audit_log`), ask the read-only assistant for cited gap summaries or draft follow-up emails, and click **Finalize & Release Follow-Ups** — which only then makes approved follow-ups visible in the Vendor Portal.

### Live Cloud Run Screenshots (`europe-central2`)

#### 1. Invite-Only Vendor Sign-In — Tenant-Scoped Access Gate
*Why it matters:* External suppliers cannot self-register; each token binds strictly to one company's `tenant_id`, forming the first layer of tenant isolation before API checks, Signed URL prefixes, and PostgreSQL RLS.

![Invite-Only Vendor Sign-In on Google Cloud Run](docs/screenshots/gcp-vendor-signin.jpg)

#### 2. Vendor Portal — Isolated Upload, File-Type Validation & Live Per-Control Progress
*Why it matters:* Shows tenant-prefixed upload validation, file-type + basic PDF heuristic checks (`Scan: CLEAN`), and per-control streaming with real `%` progress and measured ETA (built after the single synchronous 7-control request exceeded our configured 300s Cloud Run request timeout — rather than raising it toward Cloud Run's 60-minute max, I split the work into idempotent per-control requests with incremental saves and progress, while full batch re-assessments use the Cloud Run Job). Only human-approved follow-ups appear in the right-hand panel.

![Live Vendor Portal on Google Cloud Run](docs/screenshots/gcp-vendor-portal.png)

#### 3. Admin Review Console — Risk Scoring Guide, Live Gemma 3 4B Verdicts & Verbatim Citations
*Why it matters:* Separates **Confirmed Gaps** (failed/partial controls) from **Uncertainty** (missing evidence), pairs every finding with verified `[document, p. X]` quotes, and requires explicit **Approve / Edit / Reject / Finalize** sign-off before anything is final.

![Live Admin Review Console on Google Cloud Run](docs/screenshots/gcp-admin-console.png)

#### 4. Grounded Admin Assistant — Cited Gap Analysis & Human-Confirmed Drafts
*Why it matters:* Answers reviewer questions strictly from Cloud SQL findings with live `%` / ETA feedback and returns follow-up drafts requiring human confirmation rather than sending or mutating records autonomously.

![Live ADK Admin Agent — Grounded GDPR Gap Analysis](docs/screenshots/gcp-adk-admin-agent.png)

![Live ADK Admin Agent — Follow-Up Draft & Citations](docs/screenshots/gcp-adk-admin-agent2.png)

<details>
<summary>More Admin Console screenshots (remaining controls &amp; immutable audit log)</summary>

![Admin Review Console — Controls & Citations (Page 2)](docs/screenshots/gcp-admin-console-2.png)

![Admin Review Console — Audit Log & Controls (Page 3)](docs/screenshots/gcp-admin-console-3.png)

</details>

---

## Honest Numbers: Live Latency, Offline Eval Gate & Modeled Cost

Rather than mixing offline test metrics with production claims, here is what was **measured live on GCP**, what is **checked in offline CI**, and what is **modeled**:

1. **Observed Live Latency (`open-llm` Google Gemma 3 4B on Cloud Run CPU: 4 vCPU, 12 GiB RAM):**
   - Cold start (`0 → 1` instance with 3.3 GB baked weights): **~15–25s**
   - Per-control structured JSON evaluation: **~15–30s / control**
   - Full 7-control vendor packet (`nordiccloud_security_packet_2026.pdf`): **~2–3 minutes** (streamed 1 control/request)
   - Grounded Admin Console chat reply: **~20–45s** (cold) / **~15–25s** (warm)
2. **Deterministic Pipeline Gate (`python -m evals.run_ci_eval` — mock LLM & hash embeddings, \$0 API cost):**
   - Fair chunking comparison on 50 synthetic `(doc, page)` pairs (tenant isolation enabled on both): fixed-window cross-page chunking achieved `Recall@3 = 0.24`, while page-bounded, section-aware chunking achieved **`Recall@3 = 0.94`** (`Recall@5 = 1.00`, `MRR = 0.894`).
   - Verifies schema repair retries, verbatim citation rejection, `insufficient_evidence` abstention, 20 scripted tool & RBAC contract checks, and multi-turn tool-calling agent loop tests on every PR.
3. **Live Real-Model Evaluation (`--live` mode on 21 human-labeled cases, 3 vendors × 7 controls, including hidden prompt injection):**
   - Run against local Ollama (`gemma3:4b`) or deployed Cloud Run `open-llm` (`gcloud run services proxy open-llm --region europe-central2 --port 11434`):
     `python -m evals.run_ci_eval --live --model gemma3:4b --runs 3 --out reports/live_eval_report.json`
   - Reports verdict accuracy, 4×4 confusion matrix, citation-validator rejection/retry rates, abstention precision/recall, prompt-injection resistance, per-control `p50`/`p95` latency, and 3-run stability at `temperature = 0`. *(Online Vertex AI Gen AI Evaluation judge adapter is in [evals/vertex_judge.py](evals/vertex_judge.py).)*
4. **Modeled Production Unit Economics (50-page packet, 25 controls, 30% scanned):**
   - Hybrid OCR (PyMuPDF for digital pages + Document AI `eu` for scans) + pay-per-token Vertex AI Gemini Flash models at **~\$0.04/assessment** vs. **~\$37/assessment** when amortizing an always-on L4 GPU (~$620/mo) across 200 vendors/year ([docs/eval-before-after-results.md](docs/eval-before-after-results.md)).

---

## Real-World GCP Debugging & ML Infrastructure Highlights

The most instructive part of this build was debugging live failures on a fresh EU Free Trial project (full 11-item postmortem in [docs/deployment-lessons-learned.md](docs/deployment-lessons-learned.md)):

| Area | Live Issue Hit & Fixed |
| :--- | :--- |
| **Model Deployment** | Late-2026 Free Trial credits excluded Vertex AI Gemini (`404`) and AI Studio required EU prepayment (`402`). Used our `ModelRouter` abstraction to deploy private IAM-authenticated **Google Gemma 3 4B** on Cloud Run (`europe-central2`, scale-to-zero) without rewriting assessment logic. |
| **Memory & Latency Debugging** | Cloud Logging revealed an 82 MiB OOM (`8274 > 8192 MiB`) on Gemma 3 4B when `OLLAMA_NUM_PARALLEL=2` doubled KV cache; raised to `12Gi` + `OLLAMA_NUM_PARALLEL=1` + `503` retries. When the synchronous 7-control request exceeded our configured 300s Cloud Run request timeout, rather than raising the timeout (Cloud Run supports up to 60 min), I split the work into `< 1s` confirm + idempotent per-control requests with incremental Cloud SQL upserts and progress (using Cloud Run Jobs for full batch re-assessments). |
| **Build & IaC Hygiene** | Replaced flaky Cloud Shell local `docker push` (`connection refused`) with managed `europe-central2` **Cloud Build** ([cloudbuild.yaml](cloudbuild.yaml)), granted missing default Cloud Build SA IAM (`storage.objectViewer`, `artifactregistry.writer`, `logging.logWriter`), added [.gcloudignore](.gcloudignore) (cutting upload archive from `120 MiB` to `< 200 KB`), and pinned Cloud SQL `edition = "ENTERPRISE"` after Terraform Google provider v6 defaulted to `ENTERPRISE_PLUS`. |

### Enterprise Data Cloud Scale-Up Path (200 → 10,000+ Vendors)
For a 200-vendor MVP, Cloud Run + Cloud SQL (`pgvector`) keeps idle costs minimal. At enterprise scale, the design extends across Google's Data Cloud stack without changing core domain logic:
- **BigQuery + Looker:** Export anonymized risk trends and LLM eval telemetry for executive risk and model-drift dashboards.
- **Cloud Spanner / AlloyDB:** Upgrade from single-region Cloud SQL for global active-active multi-region tenants or >10M vector chunks.
- **Apache Spark (Dataproc Serverless):** Distributed batch re-indexing when migrating embedding models across millions of pages.
- **Compute Engine / GKE GPUs ([infra/gke-inference/](infra/gke-inference/)):** Flip `enable_gpu_node_pool = true` in Terraform for dedicated `vLLM` L4 GPU serving.

---

## Repository Map

| Directory | Contents |
| :--- | :--- |
| [services/](services/) | [vendor_portal/](services/vendor_portal/) · [admin_console/](services/admin_console/) · [open_llm/](services/open_llm/) (Gemma 3 4B) · [ingestion_worker/](services/ingestion_worker/) · [model_router/](services/model_router/) · [assessment_worker/](services/assessment_worker/) · [admin_agent/](services/admin_agent/) (Google ADK) · [shared/](services/shared/) (Cloud SQL & live LLM adapters) |
| [infra/](infra/) | [core/](infra/core/) · [environments/dev/](infra/environments/dev/) · [environments/prod/](infra/environments/prod/) · [gke-inference/](infra/gke-inference/) · [vertex-inference/](infra/vertex-inference/) |
| [adr/](adr/) | [0001 Compute & Auth](adr/0001-hybrid-compute-and-auth.md) · [0002 Cloud SQL pgvector + RLS](adr/0002-cloud-sql-pgvector-with-rls.md) · [0003 Hybrid Model Serving](adr/0003-hybrid-model-serving-vertex-and-gke.md) · [0004 Event-Driven Ingestion & Hybrid OCR](adr/0004-event-driven-ingestion-and-hybrid-ocr.md) · [0005 ADK Agent on Cloud Run](adr/0005-adk-agent-on-cloud-run.md) |
| [docs/](docs/) | [scoping.md](docs/scoping.md) · [architecture-options.md](docs/architecture-options.md) · [architecture.md](docs/architecture.md) · [security-and-privacy-review.md](docs/security-and-privacy-review.md) · [evaluation-and-observability.md](docs/evaluation-and-observability.md) · [delivery-and-runbook.md](docs/delivery-and-runbook.md) · [deployment-lessons-learned.md](docs/deployment-lessons-learned.md) · [demo-script.md](docs/demo-script.md) · [interview-defense.md](docs/interview-defense.md) |
| [evals/](evals/) | [run_ci_eval.py](evals/run_ci_eval.py) · [benchmark_before_after.py](evals/benchmark_before_after.py) · [live_eval_gold.py](evals/datasets/live_eval_gold.py) · [vertex_judge.py](evals/vertex_judge.py) · [fictional_suppliers.py](evals/datasets/fictional_suppliers.py) |
| [legacy/](legacy/) | Original local-only prototype files archived cleanly out of the repo root |

---

## Quick Local Verification (No GCP Account Needed)

```bash
# 1. Run all 30 cloud-service, security, auth, citation, RBAC, kill-switch & eval unit tests
python -m unittest discover -s tests -v

# 2. Run the offline deterministic pipeline gate (mock LLM & hash embeddings, $0 API cost)
python -m evals.run_ci_eval

# 3. Run the Before vs. After benchmark
python -m evals.benchmark_before_after

# 4. (Optional) Launch the Vendor Portal or Admin Console locally on localhost (offline demo mode)
uvicorn services.vendor_portal.app:app --port 8080
uvicorn services.admin_console.app:app --port 8081
```
