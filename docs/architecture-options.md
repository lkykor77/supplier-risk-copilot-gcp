# Architecture Options & Comparison — Supplier Risk AI Copilot on GCP

> **Builds on:** [docs/scoping.md](./scoping.md)  
> **Hard Constraints:** `europe-central2` (Warsaw) primary + EU multi-region fallback; strict 4-layer tenant isolation; least-privilege IAM; Terraform IaC; **un-upgraded GCP Free Trial limits** (\$300 / 90 days, `0` GPUs, ≤ 8 vCPUs/region).

---

## 1. Three Candidate Google Cloud Architectures

### Option A (Recommended): Serverless-First + Hybrid GKE Inference
*Cloud Run + Cloud Workflows + Cloud SQL (`pgvector` + RLS) + Hybrid Vertex AI / GKE Model Router*

- **Vendor Portal & Admin UI Hosting:** Two separate **Cloud Run** services (`vendor-portal` and `admin-console`) in `europe-central2`, scale-to-zero, dedicated service accounts, distinct URLs and auth policies.
- **Authentication & Authorization:**
  - *External Vendors:* **Identity Platform** (invite-only email/password or magic link; Admin provisions user and sets immutable `tenant_id` + `role=vendor` custom JWT claims).
  - *Internal Reviewers & Admins:* **Identity-Aware Proxy (IAP)** in production behind an External HTTPS Load Balancer; for the Free Trial portfolio deployment (avoiding the ~\$18/mo always-on LB + Workspace domain requirement), **Identity Platform with `role=reviewer|admin` + MFA**, keeping the IAP LB parameterized in Terraform (`enable_iap_lb = false`).
- **Document Storage:** **Cloud Storage** (`europe-central2`, uniform bucket-level access, object versioning, lifecycle rules). Vendors upload directly via short-lived, tenant-prefixed **V4 Signed URLs** (`tenants/<tenant_id>/submissions/<submission_id>/<file>`).
- **Event-Driven Ingestion & Orchestration:** GCS `OBJECT_FINALIZE` → **Eventarc** → **Pub/Sub** (with Dead-Letter Queue) → **Cloud Workflows** orchestrating two **Cloud Run Jobs/Services** (`ingestion-worker` → `assessment-worker`) with idempotency keys and exponential backoff.
- **Parsing / OCR:** **Hybrid:** Fast-path **PyMuPDF (`fitz`)** inside `europe-central2` for digital text PDFs (free, zero cross-region hop) + **Document AI Enterprise OCR (`eu` multi-region)** automatically invoked only for scanned/image-only pages.
- **Vector Store & Operational DB:** **Cloud SQL for PostgreSQL 16 + `pgvector`** (`europe-central2`, `db-f1-micro` for portfolio; stoppable when idle) with **PostgreSQL Row-Level Security (RLS)** on `tenant_id`. Stores vendors, submissions, text chunks + embeddings, findings, citations, and immutable audit logs in one transactional engine.
- **Model Serving:** Pluggable **Model Router** behind an internal interface:
  - *Default:* **Vertex AI Gemini (`gemini-2.5-flash` on EU endpoint)** — pay-per-token, \$0 idle, native JSON schema structured output.
  - *GKE Open-Weight Showcase:* Single zonal **GKE Standard** cluster in `europe-central2-a` (**\$0 management fee** for 1st zonal cluster) with a scale-to-zero `e2-standard-4` (4 vCPU, within Free Trial 8 vCPU cap) CPU node pool serving a quantized 2B–3B model (e.g., `gemma2:2b` or `qwen2.5:3b` via Ollama / `llama.cpp`) using Workload Identity and NetworkPolicies. Production L4 GPU `vLLM` node pool parameterized behind `enable_gpu_node_pool = false`.
- **Agent Runtime:** **ADK on Cloud Run** (`admin-agent`, `europe-central2`, scale-to-zero, IAM-invoked by `admin-console`). Uses Vertex AI EU Gemini with strictly read-only SQL/`pgvector` lookup tools and structured draft-suggestion tools (zero autonomous writes).

```mermaid
flowchart LR
  subgraph External["External Vendors"]
    V["Vendor Browser"]
  end

  subgraph Internal["Internal Reviewers & Admins"]
    R["Reviewer / Admin Browser"]
  end

  subgraph GCP_PL["Google Cloud — europe-central2 (Warsaw)"]
    IDP["Identity Platform\n(tenant_id & role claims)"]
    VP["Cloud Run:\nvendor-portal"]
    AC["Cloud Run:\nadmin-console"]
    ADK["Cloud Run:\nADK admin-agent"]
    GCS["Cloud Storage\ntenants/{tenant_id}/..."]
    EV["Eventarc + Pub/Sub\n(+ DLQ)"]
    WF["Cloud Workflows"]
    ING["Cloud Run Job:\ningestion-worker\n(PyMuPDF fast-path)"]
    ASM["Cloud Run Job:\nassessment-worker\n(Model Router)"]
    SQL[("Cloud SQL Postgres\n+ pgvector + RLS")]
    GKE["Zonal GKE (scale-to-0)\nOllama/llama.cpp CPU\n(prod: vLLM L4 GPU)"]
  end

  subgraph GCP_EU["Google Cloud — EU Multi-Region (eu / europe-west4)"]
    DOCAI["Document AI OCR\n(scanned pages only)"]
    VTX["Vertex AI Gemini\n+ Text Embeddings"]
  end

  V --> IDP --> VP
  VP -- "V4 Signed URL" --> GCS
  GCS --> EV --> WF
  WF --> ING
  ING -- "scanned pages" --> DOCAI
  ING -- "embeddings" --> VTX
  ING --> SQL
  WF --> ASM
  ASM --> SQL
  ASM -- "default" --> VTX
  ASM -. "open-weight toggle" .-> GKE
  R --> IDP --> AC
  AC --> SQL
  AC --> ADK
  ADK --> SQL
  ADK --> VTX
```

---

### Option B: Fully Managed Vertex AI & Firebase Stack ("Low-Ops Managed PaaS")
*Firebase App Hosting + Vertex AI RAG Engine / Vector Search + Vertex AI Model Garden + Vertex AI Agent Engine*

- **Hosting:** **Firebase App Hosting** (Next.js/Node) for Vendor Portal & Admin UI.
- **Auth:** Firebase Auth / Identity Platform for both vendors and internal users.
- **Storage:** Cloud Storage (`europe-central2`).
- **Ingestion:** GCS → Eventarc → Cloud Run service (direct choreography, no Cloud Workflows).
- **Parsing / OCR:** **Document AI (`eu`)** for all PDFs unconditionally.
- **Vector Store:** **Vertex AI RAG Engine** (managed chunking/indexing) or **Vertex AI Vector Search** + **Firestore** for operational metadata (vendors, review states, audit logs).
- **Model Serving:** **Vertex AI Gemini API** + **Vertex AI Model Garden** (MaaS / deployed endpoints).
- **Agent Runtime:** **Vertex AI Agent Engine** (fully managed ADK runtime with managed session/memory service).

**Why we challenge Option B:**
- **Tenant isolation & GDPR erasure friction:** Splitting operational state (Firestore) from embeddings (Vertex AI Vector Search / RAG Engine) breaks transactional consistency—cascading GDPR Right-to-Erasure requires distributed compensating cleanup across two stores, and Vector Search lacks native SQL Row-Level Security.
- **Cost & Free Trial blocker:** Vertex AI Vector Search requires an always-on Index Endpoint (~\$70+/mo minimum even with 200 vendors), and deploying open-weight models on Vertex AI Model Garden endpoints requires dedicated GPU quota (`0` on Free Trial) and costs \$600+/mo always-on.
- **Regional availability & interview signal:** Vertex AI Agent Engine and RAG Engine have narrower regional availability (requiring `europe-west4`/`europe-west1` rather than `europe-central2`), and abstracting away GKE + RAG internals reduces opportunities to demonstrate Kubernetes, Workload Identity, and fine-grained citation engineering in an FDE interview.

---

### Option C: Kubernetes-Centric Sovereign Stack ("All-in GKE + AlloyDB")
*GKE for everything + Open-Source OCR + AlloyDB (`pgvector`/ScaNN) + Self-Hosted `vLLM` GPUs*

- **Hosting:** All apps, workers, ADK agent, OCR, and LLM inference run on **GKE** in `europe-central2`, fronted by GKE Gateway API + IAP.
- **Auth:** Identity Platform (vendors) + IAP on GKE Gateway (admins).
- **Storage:** Cloud Storage (`europe-central2`).
- **Ingestion:** Pub/Sub pull subscribers + KEDA-scaled Kubernetes Jobs on GKE.
- **Parsing / OCR:** Self-hosted **Docling / PaddleOCR / Tesseract** containers on GKE (100% inside `europe-central2`, zero external API calls).
- **Vector Store:** **AlloyDB for PostgreSQL** (`pgvector` + Google ScaNN index) — or **BigQuery Vector Search** (note: BigQuery is optimized for batch analytics, not low-latency transactional HITL review workflows or GDPR row-level deletes).
- **Model Serving:** Open-weight LLM (`vLLM`) on GKE L4/A100 GPU node pools in `europe-central2`.
- **Agent Runtime:** ADK containerized on GKE.

**Why we challenge Option C:**
- **Violates Free Trial quotas & budget:** AlloyDB minimum cluster (~\$200+/mo, 2+ vCPUs) + always-on GKE control plane/system nodes + L4 GPUs (**impossible on Free Trial `0` GPU quota**, ~\$800–\$1,200/mo in prod) blows past both the 8 vCPU regional cap and \$300 credits.
- **Over-engineered for 200 vendors:** Running K8s operators, KEDA, self-hosted OCR, and AlloyDB for 1–2 assessments/day creates high operational burden with no business benefit at this scale.
- **Still valuable to cite in the interview:** Option C is the **exact enterprise sovereign target** if a regulated bank/defense customer later mandates *zero* data leaving `europe-central2` (not even to `eu` multi-region Document AI or Vertex AI).

---

## 2. Side-by-Side Comparison Matrix

| Criterion | Option A: Serverless + Hybrid GKE (Recommended) | Option B: Fully Managed Vertex + Firebase | Option C: All-in GKE Sovereign |
| :--- | :--- | :--- | :--- |
| **Est. Monthly Cost (Portfolio / Idle)** | **\$10–\$20/mo** (Cloud Run \$0 idle, Cloud SQL micro stoppable, Zonal GKE \$0 control plane + 0 nodes idle, Vertex pay-per-token) | **\$80–\$150/mo** (Vector Search endpoint always-on; Model Garden GPU impossible on Free Trial) | **\$800–\$1,200+/mo** (AlloyDB + GKE nodes + L4 GPUs — **exceeds Free Trial quotas**) |
| **Fits Un-Upgraded GCP Free Trial?** | **Yes** (`0` GPUs, ≤ 4 vCPUs active for GKE CPU demo, < \$300 over 90 days) | **Partial** (No Model Garden GPU; Vector Search burns credits while idle) | **No** (Requires GPU quota + > 8 vCPUs) |
| **Operational Burden** | **Low–Medium** (Serverless core; GKE isolated to 1 optional Terraform module) | **Lowest** (Fully managed PaaS, minimal infra) | **High** (Cluster upgrades, KEDA, self-hosted OCR, GPU drivers, AlloyDB) |
| **Ingestion & Assessment Latency** | **Fast** (PyMuPDF ms + Document AI for scans; Gemini Flash < 30–60s/packet; GKE CPU ~3–5m demo mode) | **Fast** (Document AI + Gemini Flash) | **Medium–Fast** (Fast with L4 GPU `vLLM`; slower OCR on CPU) |
| **Data Residency & Privacy Posture** | **Strong (EU-strict)** — All storage, DB, vectors, apps in `europe-central2`; AI/OCR pinned to EU (`eu` / `europe-west4`) with zero-data-retention; DB-level RLS | **Good (EU)** — Storage in Warsaw, but RAG/Agent Engine/OCR live in `europe-west4`/`eu`; split-store GDPR erasure | **Maximum (Warsaw-only)** — Zero bytes leave `europe-central2`; requires enterprise GPU budget |
| **Tenant Isolation Strength** | **4-Layer Defense-in-Depth** (JWT claim + API middleware + GCS Signed URL prefix + Postgres RLS) | **3-Layer** (JWT + API + Vector namespace filter; no DB-level RLS across split stores) | **4-Layer** (Same as A + K8s NetworkPolicies + VPC-SC ready) |
| **FDE Interview Signal** | **Highest** — Demonstrates Cloud Run, Workflows, Eventarc, `pgvector`+RLS, Vertex AI, ADK, **and** GKE Workload Identity/Terraform FinOps tradeoffs | **Medium** — Looks like a thin wrapper around managed AI APIs; weaker K8s/data-isolation story | **High on K8s, Poor on Pragmatism** — Interviewers will challenge over-engineering & cost for 200 vendors |

---

## 3. Recommendation & Architecture Decision Records

**Recommended Architecture:** **Option A (Serverless-First + Hybrid GKE Inference)**.  
It hits the sweet spot an FDE is hired to find: **pragmatic serverless economics** for spiky 200-vendor workloads, **hard database-enforced tenant isolation** (`pgvector` + Postgres RLS), **EU data residency**, and a **clean hybrid GKE open-weight module** that works inside un-upgraded GCP Free Trial quotas while documenting the exact enterprise GPU upgrade path.

### Architecture Decision Records (Top 5 Decisions)
1. [ADR-0001: Hybrid Compute Hosting (Cloud Run + Scale-to-Zero GKE) & Auth Boundary](../adr/0001-hybrid-compute-and-auth.md)
2. [ADR-0002: Unified Operational & Vector Store with Cloud SQL (`pgvector`) + RLS](../adr/0002-cloud-sql-pgvector-with-rls.md)
3. [ADR-0003: Pluggable Hybrid Model Serving (Vertex AI Gemini Default + GKE Open-Weight Toggle)](../adr/0003-hybrid-model-serving-vertex-and-gke.md)
4. [ADR-0004: Event-Driven Ingestion Orchestration (Eventarc + Workflows) & Hybrid OCR](../adr/0004-event-driven-ingestion-and-hybrid-ocr.md)
5. [ADR-0005: ADK Agent Runtime on Cloud Run with Read-Only & Suggestion-Only HITL Guardrails](../adr/0005-adk-agent-on-cloud-run.md)
