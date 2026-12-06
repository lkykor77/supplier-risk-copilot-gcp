# Scoping & Requirements — Supplier Risk AI Copilot on Google Cloud

> **Status:** Draft v1 (Discovery Output)  
> **Target Environment:** Google Cloud Platform — primary region `europe-central2` (Warsaw), EU multi-region fallback for managed AI/OCR services  
> **Baseline:** Migrating local prototype (`Supplier_Risk_AI_Copilot`: Python + JS, local PDF/OCR, LM Studio, local RAG, ISO 27001 / NIST CSF scoring, HITL review, 64 tests) to a production-grade, portfolio-ready multi-component GCP system.

---

## 1. Executive Summary & Scale Profile

The Supplier Risk AI Copilot automates first-pass third-party security and privacy risk assessments against **ISO 27001**, **NIST CSF**, and **GDPR** while keeping a human reviewer strictly in control of final verdicts and vendor communications.

| Dimension | Production Design Target (MVP) | Live Demo / Portfolio Target |
| :--- | :--- | :--- |
| **Active Vendors (Tenants)** | 200 (architecturally scalable to 2,000+ without redesign) | 3–5 seeded demo vendors |
| **Internal Users** | 5–15 Security Reviewers, 2–3 Admins | 1–2 demo accounts (Reviewer + Admin) |
| **Submission Cadence** | Annual reassessment (~200/yr ≈ 1–2/business day) + ad-hoc incident updates (bursts of 5–10/day) | On-demand during live interview demo |
| **Packet Size per Submission** | 3–10 files (PDFs + JSON questionnaires), 20–150 pages total (~30% scanned/OCR), max 25 MB/file | 1–3 PDFs (10–40 pages) |
| **Budget Ceiling** | Portfolio / GCP Free Trial (\$300 / 90-day credits) | Scale-to-zero when idle; < \$10/mo idle, ephemeral GPU only during demo |

---

## 2. FDE Discovery Challenges & Key Tradeoffs

Before locking requirements, four initial assumptions were explicitly challenged during discovery:

1. **GCP Free Trial Quotas (Hard Constraint: \$300 / 90 days, 0 GPUs, ≤ 8 vCPUs/region) vs. GKE Model Serving**
   - *Reality check:* Un-upgraded GCP Free Trial accounts have **`GPUS_ALL_REGIONS = 0`** and a **≤ 8 vCPU per-region cap** (and automatically stop rather than charging a credit card when credits expire). Live GPU serving on GKE is therefore impossible on a pure Free Trial account.
   - *Decision:* Stay strictly within Free Trial quotas (no paid account upgrade). Build a **Model Router abstraction** with **Vertex AI (Gemini EU — pay-per-token, \$0 idle)** as the default engine and a **GKE open-weight serving** backend that runs a quantized small open-weight model (e.g., `gemma2:2b` / `qwen2.5:3b` via Ollama / `llama.cpp`) on a **scale-to-zero CPU node pool** (1x `e2-standard-4`, 4 vCPUs — under the 8 vCPU Free Trial limit, on a single zonal GKE cluster with \$0 control-plane fee). Parameterize a production L4 GPU (`vLLM`) node pool in Terraform (`enable_gpu_node_pool = false`) so the exact enterprise GPU upgrade path is documented and interview-defensible without exceeding Free Trial limits.
2. **Single User per Vendor Tenant vs. Multi-User-Ready Data Model**
   - *Challenge:* Limiting a vendor tenant to one InfoSec Officer is operationally brittle in real life (PTO, turnover, or Legal/DPO uploading GDPR DPAs while IT Ops uploads SOC 2 reports).
   - *Decision:* Keep the **MVP UX simple** (invite-only, 1 primary InfoSec contact per vendor), but model **`tenant (1) -> (*) vendor_users`** from day 1 using a `tenant_id` custom claim on every identity token. Supporting additional users per vendor in v2 then requires zero schema or auth migration.
3. **`europe-central2` (Warsaw) Strictness vs. EU Multi-Region Fallback**
   - *Challenge:* Not all Vertex AI Gemini endpoints, Document AI processors, or GPU SKUs are available in `europe-central2`.
   - *Decision:* Pin all persistent data (GCS buckets, operational DB, vector store) and core Cloud Run services to **`europe-central2`**. Route managed OCR (Document AI `eu` multi-region) and Vertex AI inference/embeddings to **EU regions** (`europe-west4` / `europe-west1` / `eu` endpoint) under Google Cloud's zero-data-retention enterprise terms. Document every cross-region EU data hop explicitly.
4. **GDPR as Two Distinct Layers**
   - *Clarification:* Adding GDPR affects both (a) the **Assessment Framework** (new vendor controls for Art. 28 DPA, Art. 32 technical/org measures, Art. 33 72-hour breach notification, sub-processors, transfers) and (b) **Platform Compliance** (right-to-erasure cascading deletes across GCS, DB, and vector store; PII scrubbing from LLM/app logs; retention schedules).

---

## 3. Personas

| Persona | Who They Are | Primary Goals | Access Scope |
| :--- | :--- | :--- | :--- |
| **Vendor (Supplier InfoSec Officer)** | External security/compliance lead at a supplier organization | Sign in via invite, upload annual security packets or post-incident evidence updates, verify upload/processing status | Strictly isolated to **their own `tenant_id`**. Cannot see other vendors, internal risk scores, or unapproved draft findings. |
| **Reviewer (Internal Security Analyst)** | Internal TPRM / InfoSec analyst | Inspect AI-generated control verdicts with exact document + page citations, override verdicts/scores, ask the ADK agent for cross-vendor insights and suggested actions, approve & export final reports/follow-ups | Read/write assessments across assigned or all vendors; approve/finalize assessments; read-only + suggestion-mode ADK agent. |
| **Admin (Platform / TPRM Lead)** | Internal security operations / platform owner | Onboard/invite vendors, manage tenant lifecycle (including GDPR offboarding/erasure), configure control frameworks and model routing (Vertex AI vs. GKE), monitor pipeline health & evaluation metrics | Full platform administration, tenant provisioning/deletion, audit log inspection, model & framework configuration. |

---

## 4. User Journeys

### Journey A — Vendor Onboarding & Annual Evidence Submission (MVP: One-Way)
1. **Admin** creates a vendor tenant (`tenant_id`) and triggers an invite email to the vendor's InfoSec Officer.
2. **Vendor** activates their account (invite-only) and lands on their isolated portal.
3. **Vendor** selects submission type (`Annual Reassessment` or `Incident Evidence Update`) and uploads PDFs / JSON questionnaires directly via short-lived, tenant-scoped **GCS Signed URLs**.
4. **Portal** displays submission receipt and processing status (`Uploaded -> Parsing & Indexing -> Under Internal Review`).

### Journey B — Automated Ingestion & Control Assessment Pipeline
1. GCS upload emits an Eventarc / Pub/Sub event carrying `{tenant_id, submission_id, object_uri}`.
2. **Ingestion Worker** parses digital PDFs, OCRs scanned pages (Document AI EU / fallback parser), chunks text while preserving `{tenant_id, doc_id, submission_version, page_number, section_heading}`, generates embeddings, and upserts into the tenant-partitioned RAG store.
3. **Assessment Worker** retrieves top-k evidence chunks *strictly filtered by `tenant_id` and `submission_id`* for each ISO 27001 / NIST CSF / GDPR control, invokes the configured LLM backend (Vertex AI Gemini or GKE open-weight model) with structured JSON schema enforcement, validates citations against actual chunk metadata, computes the deterministic risk score, and persists findings in `PENDING_REVIEW` state.

### Journey C — Human-in-the-Loop Review & ADK Agent Assistance
1. **Reviewer** opens a vendor in the Admin UI, views overall risk score, control-by-control verdicts (`Pass` / `Partial` / `Fail` / `Insufficient Evidence`), and clicks any citation to inspect the exact source excerpt + page number.
2. **Reviewer** chats with the **ADK Agent** (e.g., *"Compare Acme's incident response evidence against our GDPR Art. 33 requirement and draft 3 follow-up questions"* or *"Which vendors failed admin MFA?"*).
3. **ADK Agent** uses read-only retrieval tools to ground answers in cited evidence and returns **suggested actions** (e.g., draft follow-up questions, recommended verdict adjustment, remediation checklist).
4. **Reviewer** edits/accepts/rejects findings and clicks **Approve Assessment**. The system records an immutable approval audit event and enables report / follow-up question export (JSON/Markdown/PDF).

### Journey D — Incident-Triggered Ad-Hoc Update
1. A supplier notifies the company of a security incident and uploads an incident report + updated control evidence as a new `submission_version` (`Incident Update`).
2. Pipeline ingests and runs a targeted or full reassessment linked to the new version while retaining the prior annual baseline for side-by-side comparison.

### Journey E — Admin Tenant Offboarding (GDPR Erasure)
1. **Admin** initiates vendor offboarding.
2. System executes a cascading delete of raw/parsed GCS objects, vector embeddings, and vendor-submitted artifacts for that `tenant_id`, while retaining only minimal anonymized/legal audit metadata required by policy.

---

## 5. Functional Requirements

| ID | Area | Requirement | Priority |
| :--- | :--- | :--- | :--- |
| **FR-1** | Vendor Portal | Invite-only vendor authentication; strict tenant isolation enforced on every API call and GCS signed URL; upload PDFs & JSON questionnaires tagged as `annual` or `incident_update`; display processing status. | MVP |
| **FR-2** | Ingestion Pipeline | Event-driven ingestion of JSON, text PDFs, and scanned PDFs (OCR); chunking with mandatory provenance metadata (`tenant_id`, `doc_id`, `submission_version`, `page`, `section`); embedding generation and tenant-isolated indexing. | MVP |
| **FR-3** | Model Serving | Pluggable model router supporting (a) **Vertex AI Gemini** (default, pay-per-token) and (b) **Open-weight model on GKE** (demonstrable toggle); strict structured-output JSON validation with retry/fallback on schema violations. | MVP |
| **FR-4** | Assessment Pipeline | Evaluate vendor evidence against ISO 27001, NIST CSF, and **GDPR** controls; produce per-control verdict, confidence/gap rationale, follow-up questions, deterministic risk score, and verifiable `{document, page}` citations; enforce `PENDING_REVIEW -> APPROVED` HITL gate. | MVP |
| **FR-5** | Admin UI & ADK Agent | Browse vendors, submission versions, risk scores, findings, and cited evidence; approve/override verdicts; export final report & follow-up list; chat with an **ADK Agent** that looks up vendor data and **suggests actions** (never auto-executes state mutations). | MVP |
| **FR-6** | Eval, Observability & CI/CD | Automated RAG & structured-output evaluation harness (extending existing 64 tests + `rag_eval.py`); structured logs, traces, latency/token/cost metrics; Terraform IaC (`infra/`); GitHub Actions CI/CD with secret scanning and test gates. | MVP |
| **FR-7** | Two-Way Vendor Remediation | Expose approved follow-up questions in the Vendor Portal so vendors can reply per-question and upload targeted supplemental evidence. | v2 |

---

## 6. Non-Functional Requirements (NFRs)

### Latency & Throughput
- **Ingestion + Full Assessment (Async):** P95 < **5 minutes** for a typical 50-page packet (≤ 15 minutes for 150-page heavily scanned PDFs).
- **Admin UI & Vendor Portal API:** P95 < **500 ms** for CRUD/browsing endpoints.
- **ADK Agent Chat:** Time-to-first-token (TTFT) < **3 seconds**; full grounded response < **10 seconds**.
- **Throughput:** Sustain 10 concurrent vendor packet uploads/assessments without queuing failures (horizontal autoscaling on Cloud Run + Pub/Sub backpressure + Dead-Letter Queue).

### Availability, Backup & Recovery
- **Availability Target:** **99.5%** during EU business hours (07:00–20:00 CET) for MVP; single-region deployment in `europe-central2` (no costly active-active multi-region overhead).
- **RPO / RTO:** RPO ≤ **24 hours** (automated daily DB backups + GCS versioning); RTO ≤ **4 hours** (reproducible Terraform + stateless containers).

### Data Residency & Privacy
- **Primary Storage & Core Compute:** `europe-central2` (Warsaw) for GCS buckets, operational database, vector store, and Cloud Run services.
- **AI & OCR Processing:** Strictly within **EU regions** (`europe-west4` / `europe-west1` / Document AI `eu` multi-region). Zero US/global endpoint calls for supplier data.
- **Data Governance:** No supplier document text used for foundation model training; PII/document content excluded from raw application debug logs.

### Retention & Compliance (GDPR)
- **Active Retention:** Raw documents and assessments retained for contract duration + configurable audit window (default 3 years; configurable per policy).
- **Right to Erasure:** Admin-triggered tenant purge deletes all raw GCS objects, extracted text, and vector chunks for a `tenant_id` within **24 hours**, logging a deletion receipt.
- **Auditability:** Immutable audit log of every submission upload, AI run (model version + prompt version + timestamp), reviewer override, and final approval.

### Security & Tenant Isolation
- **Defense-in-Depth Isolation:** Tenant boundary enforced at **4 layers**: (1) Auth token `tenant_id` claim, (2) API authorization middleware, (3) Storage prefix / signed-URL scoping (`gs://<bucket>/tenants/<tenant_id>/...`), and (4) Mandatory `tenant_id` filter at the database/vector-query layer (never relying on LLM prompts for isolation).
- **Least-Privilege IAM:** Dedicated GCP Service Account per component (Vendor Portal, Ingestion Worker, Assessment Worker, Admin/ADK Service, GKE Workload Identity) with narrowest IAM roles.
- **Encryption:** TLS 1.3 in transit; AES-256 at rest (Google-managed keys in MVP; CMEK via Cloud KMS in v2).

### Cost & Portfolio FinOps (Strict Free Trial Limits)
- **Hard Quota Envelope:** Strictly within un-upgraded **GCP Free Trial** limits: **\$300 / 90-day credits**, **`0` GPUs**, and **≤ 8 vCPUs per region** (zero risk of credit card charges).
- **Idle Cost Target:** **< \$15/month** in credits when idle (Cloud Run scale-to-zero, micro DB or teardown script, Vertex AI pay-per-token, single zonal GKE cluster with \$0 control-plane fee and CPU inference node pool scaled to `0`).
- **Hard Guardrails:** GCP Billing Budget alerts at **\$25, \$50, \$100**; documented `terraform destroy` / scale-to-zero runbook.

---

## 7. Out-of-Scope Items (MVP)

To keep the MVP focused and buildable in ~3 weeks, the following are explicitly **out of scope** for MVP:
- Two-way vendor messaging / in-portal remediation replies to follow-up questions (v2).
- Enterprise SSO / SAML / OIDC federation for external vendors (MVP uses invite-only Identity Platform / email+password or magic link).
- Automated virus/malware sandboxing pipeline beyond basic file type/size validation (v2: Cloud Run + ClamAV / VirusTotal scan stage).
- Autonomous agent actions (sending emails, auto-approving findings, auto-updating vendor risk tiers without human sign-off).
- Customer-Managed Encryption Keys (CMEK), VPC Service Controls (VPC-SC), and multi-region active-active failover (documented as enterprise hardening in v2).
- Integrations with external GRC/ticketing tools (Jira, ServiceNow, Slack) — v2.

---

## 8. Assumptions Register

| ID | Assumption | Impact if Wrong | Validation / Mitigation |
| :--- | :--- | :--- | :--- |
| **A-01** | Project will remain strictly on an un-upgraded GCP Free Trial account (\$300 credits, `0` GPUs, ≤ 8 vCPUs/region). | Live GPU serving (vLLM on L4/A100) cannot be executed in this account; CPU inference on GKE has higher latency (~10–30s/control) and smaller model size (2B–3B). | Use **Vertex AI Gemini (EU)** as the default fast/accurate backend; run a quantized 2B–3B open-weight model on a scale-to-zero GKE CPU node pool (`e2-standard-4`, 4 vCPUs) to prove K8s/Workload Identity/NetworkPolicy serving live, and keep the L4 GPU vLLM node pool parameterized (`enable_gpu_node_pool = false`) in Terraform for production. |
| **A-02** | EU multi-region (`eu` / `europe-west4` / `europe-west1`) is acceptable for Vertex AI and Document AI while persistent data stays in `europe-central2`. | If a strict customer requires Warsaw-only inference, Vertex AI Gemini/Document AI cannot be used directly. | Model Router already supports self-hosted open-weight models on GKE in `europe-central2` (or EU fallback), directly answering this enterprise objection in the interview. |
| **A-03** | Typical vendor packets are ≤ 150 pages and ≤ 25 MB/file. | Very large packets (500+ page SOC 2 + pen tests) could hit Cloud Run timeouts or LLM context limits. | Asynchronous Pub/Sub + chunked RAG architecture handles large files; increase Cloud Run Jobs timeout (up to 60 min) if needed. |
| **A-04** | Existing ~20 buyer controls + 5–8 new GDPR controls are sufficient for MVP demo and evaluation. | Full ISO 27001 Annex A (93 controls) would increase LLM token cost and assessment latency ~4x. | Control catalog is data-driven (JSON/DB), so expanding to full Annex A requires no code changes. |
| **A-05** | Only synthetic / redacted sample supplier documents will be uploaded during portfolio development and live demos. | Uploading real confidential third-party PDFs into a portfolio GCP project would create legal/GDPR liability. | Strictly use synthetic demo packets (`examples/` / generated PDFs) in the demo environment. |
| **A-06** | Single-user-per-tenant UX is sufficient for MVP, backed by a multi-user-ready `tenant_id` schema. | If a vendor requires multiple uploaders immediately, admin would need a "invite additional user" UI button. | Schema & JWT claims already support N users per tenant; adding the UI button is a trivial v2 increment. |

---

## 9. Three-Week MVP Slice vs. v2 Roadmap

### 3-Week MVP Build Plan (Demo-Ready for FDE Interview)

- **Week 1 — Foundation, Terraform & Ingestion Pipeline**
  - Provision core GCP infra via Terraform (`infra/`): `europe-central2` GCS buckets, Artifact Registry, Pub/Sub + DLQ, Cloud SQL (Postgres + `pgvector`) or Firestore + vector index, per-service IAM Service Accounts, Billing Budget alerts.
  - Deploy **Vendor Portal** (Cloud Run + Identity Platform invite-only auth + tenant-scoped GCS Signed URL uploads + status view).
  - Build event-driven **Ingestion Worker** (Cloud Run): Document AI EU OCR / PyMuPDF fallback, provenance-preserving chunking, Vertex AI EU embeddings, tenant-partitioned vector indexing.
- **Week 2 — Model Router, Assessment Pipeline & Hybrid GKE Showcase**
  - Port and upgrade the assessment engine + deterministic risk scoring + **GDPR control pack** (ISO 27001 + NIST CSF + GDPR).
  - Implement **Model Router**: default **Vertex AI Gemini (EU)** + toggleable **GKE open-weight model** (`infra/gke-inference/` Terraform module with Workload Identity, NetworkPolicy, single zonal cluster with \$0 management fee, scale-to-zero `e2-standard-4` CPU pool for quantized 2B–3B model, plus parameterized `enable_gpu_node_pool = false` L4 GPU spec for production).
  - Enforce structured-output validation, citation verification, and `PENDING_REVIEW -> APPROVED` HITL persistence + immutable audit log.
- **Week 3 — Admin UI, ADK Agent, Evals, Observability & CI/CD**
  - Build **Admin Interface** (Cloud Run): vendor list, versioned submissions, control findings with clickable page citations, reviewer override & approval, report export, GDPR tenant-purge button.
  - Integrate **ADK Agent** in Admin UI: read-only vendor/evidence lookup tools + structured action-suggestion tools (draft follow-ups, compare vendors, suggest mitigations — human approves).
  - Wire **Evaluation harness** (port 64 unit tests + RAG citation/faithfulness evals into GitHub Actions CI/CD), Cloud Logging/Trace/Monitoring dashboard, and rehearse end-to-end demo + teardown runbook.

### v2 Backlog (Post-MVP / Enterprise Production Hardening)
1. **Two-Way Vendor Remediation Loop:** Vendors view approved follow-up questions in the portal, reply inline, and upload targeted supplemental evidence.
2. **Enterprise Security Hardening:** CMEK (Cloud KMS) for GCS/DB/Vertex AI, VPC Service Controls (VPC-SC) perimeter, Cloud Armor WAF, and ClamAV malware-scanning stage on upload.
3. **Multi-User Vendor RBAC & Federated SSO:** Self-managed vendor team invites (InfoSec + Legal/DPO) and SAML/OIDC federation.
4. **Full Control Catalog & Drift Detection:** Expand to full ISO 27001 Annex A (93 controls) + automated delta-highlighting between annual baseline and post-incident submissions.
5. **External Integrations & Notifications:** Email/Slack notifications, Jira/ServiceNow ticket creation for approved follow-up items, and automated scheduled reassessment reminders.
6. **Production GKE GPU Serving:** Multi-zone L4/A100 GPU node pools with vLLM continuous batching, autoscaling on GPU/KV-cache metrics, and canary model rollouts.
