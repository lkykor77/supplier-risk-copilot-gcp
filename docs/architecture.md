# System Architecture — Supplier Risk AI Copilot on Google Cloud

> **Builds on:** [docs/scoping.md](./scoping.md), [docs/architecture-options.md](./architecture-options.md), and [ADR-0001..0005](../adr/0001-hybrid-compute-and-auth.md)  
> **Primary Region:** `europe-central2` (Warsaw) | **Managed AI/OCR Fallback:** EU Multi-Region (`eu` / `europe-west4`)  
> **Quota Envelope:** Un-upgraded GCP Free Trial (\$300 / 90d, `0` GPUs, ≤ 8 vCPUs/region)

---

## 1. End-to-End Architecture Diagram (One-Slide View)

**Legend:** `🔒 PII/Confidential at Rest` = encrypted persistent storage of supplier documents, chunks, or findings · `SA:` = dedicated least-privilege GCP Service Account · Numbered edges follow the lifecycle **1 Upload → 2 Orchestrate → 3 Parse/OCR → 4 Embed → 5 Index → 6 Assess → 7 Review/ADK → 8 Approve & Follow-Up**.

```mermaid
flowchart LR
  subgraph INTERNET["Trust Boundary 1: Public Internet"]
    V["Vendor Browser\n(Supplier InfoSec)"]
    R["Reviewer / Admin\nBrowser"]
  end

  subgraph EDGE["Trust Boundary 2: Auth & Portal Zones — europe-central2"]
    direction TB
    IDP["Identity Platform\n(Invite-Only Vendors:\ntenant_id claim;\nAdmins: RBAC/MFA\nor Prod IAP LB)"]
    subgraph VZONE["Vendor Zone (External)"]
      VP["Cloud Run: vendor-portal\nSA: sa-vendor-portal"]
    end
    subgraph AZONE["Internal Admin Zone"]
      AC["Cloud Run: admin-console\nSA: sa-admin-console"]
      ADK["Cloud Run: admin-agent (ADK)\nIngress: internal\nSA: sa-admin-agent"]
    end
  end

  subgraph DATAPLANE["Trust Boundary 3: Data & Compute Plane — europe-central2 (Warsaw)"]
    direction TB
    GCS[("Cloud Storage 🔒\ntenants/{tenant_id}/...\n(Raw PDFs / JSON)")]
    EV["Eventarc + Pub/Sub (+ DLQ)\nSA: sa-eventarc-invoker"]
    WF["Cloud Workflows\nSA: sa-workflows-orch"]
    ING["Cloud Run Job:\ningestion-worker\n(PyMuPDF fast-path)\nSA: sa-ingestion-worker"]
    ASM["Cloud Run Job:\nassessment-worker\n(Model Router)\nSA: sa-assessment-worker"]
    SQL[("Cloud SQL Postgres 16 🔒\npgvector + RLS (tenant_id)\nFindings, Chunks, Audit Log")]
    GKE["Zonal GKE (scale-to-0)\nOllama/llama.cpp CPU 2B-3B\n(Prod: vLLM L4 GPU)\nWI: sa-gke-inference"]
    OBS["Secret Manager +\nCloud Logging / Trace / Monitoring\n(No raw PDF text logged)"]
  end

  subgraph EUAI["Trust Boundary 4: EU Managed AI Plane — eu / europe-west4 (Zero Data Retention)"]
    DOCAI["Document AI OCR (eu)\nScanned pages only"]
    VTX["Vertex AI (europe-west4)\nGemini Flash + Embeddings"]
  end

  V -->|"1a. Login (JWT)"| IDP
  V -->|"1b. Request Signed URL"| VP
  VP -.->|"1c. Mint V4 Signed URL"| GCS
  V -->|"1d. Direct HTTPS PUT"| GCS

  GCS -->|"2a. OBJECT_FINALIZE"| EV
  EV -->|"2b. Trigger"| WF
  WF -->|"3a. Run ingest"| ING
  ING -->|"3b. Read raw doc"| GCS
  ING -->|"3c. OCR scans"| DOCAI
  ING -->|"4. Embed chunks"| VTX
  ING -->|"5. Upsert chunks+vectors"| SQL

  WF -->|"6a. Run assess"| ASM
  ASM -->|"6b. RLS vector query"| SQL
  ASM -->|"6c. Default LLM"| VTX
  ASM -.->|"6d. Open-weight toggle"| GKE
  ASM -->|"6e. Save PENDING_REVIEW"| SQL

  R -->|"7a. Login (MFA/IAP)"| IDP
  R -->|"7b. Browse & chat"| AC
  AC -->|"7c. Read/Review"| SQL
  AC -->|"7d. IAM invoke"| ADK
  ADK -->|"7e. SELECT-only role"| SQL
  ADK -->|"7f. Grounded chat & drafts"| VTX
  AC -->|"8. Approve + Export Follow-Up"| SQL
```

---

## 2. Where Confidential Supplier Data & PII Live

| Store / Boundary | Data Held | Residency | Encryption & Access Control | Retention / GDPR Erasure |
| :--- | :--- | :--- | :--- | :--- |
| **Cloud Storage (`raw-docs`)** | Raw supplier PDFs, SOC 2 reports, JSON questionnaires | `europe-central2` | AES-256 (CMEK in v2), Uniform Bucket Access, tenant-prefixed V4 Signed URLs | Versioned; hard-deleted on Admin GDPR tenant purge |
| **Cloud SQL (`pgvector` + RLS)** | Vendor profiles, extracted text chunks, embeddings, findings, citations, reviewer overrides, audit logs, ADK sessions | `europe-central2` | Private IP / Cloud SQL Auth Proxy, TLS, PostgreSQL **RLS on `tenant_id`** | Cascading `DELETE` by `tenant_id` (retains anonymized legal audit stub only) |
| **Document AI (`eu`) & Vertex AI (`europe-west4`)** | Ephemeral scanned page images / prompt chunks **in transit & memory only** | EU only (`eu` / `europe-west4`) | TLS 1.3; Google Cloud Enterprise AI **zero-data-retention / no model training** | **0 seconds at rest** (stateless inference) |
| **Zonal GKE (`europe-central2-a`)** | Ephemeral prompt chunks in pod RAM when open-weight toggle is active | `europe-central2` | Private ClusterIP, default-deny `NetworkPolicy`, Workload Identity | **0 seconds at rest** (no persistent disk for prompts) |
| **Cloud Logging / Trace** | Structured operational metadata (`tenant_id`, `submission_id`, `latency_ms`, `token_count`, `status`) | `europe-central2` (log bucket) | IAM-scoped log viewers; **strict PII redaction** (raw PDF text & prompts never logged) | 90-day operational log retention |

> **FDE Risk Callout (Common Interview Trap):** Even if your DB and GCS are locked down, **Cloud Workflows execution logs** and **unfiltered Python exception tracebacks** can accidentally leak confidential PDF snippets into Cloud Logging! Mitigation: pass **GCS URIs and UUIDs only** through Eventarc/Pub/Sub/Workflows (never document text), and enforce structured logging with a redaction filter in all workers.

---

## 3. Service Account Caller Matrix (Least-Privilege IAM)

Every runtime component uses its own dedicated GCP Service Account—zero use of the default Compute Engine service account.

| Caller Component | Service Account | Calls / Targets | Exact Scoped Roles / Grants |
| :--- | :--- | :--- | :--- |
| **Vendor Portal** (`Cloud Run`) | `sa-vendor-portal` | GCS (`raw-docs`), Cloud SQL, Identity Platform | `roles/storage.objectCreator` (via Signed URL signing `iam.serviceAccountTokenCreator` on self), `roles/cloudsql.client`, DB role `vendor_portal_role` (RLS enforced) |
| **Eventarc Trigger** | `sa-eventarc-invoker` | Cloud Workflows | `roles/workflows.invoker` (specific workflow only) |
| **Cloud Workflows** | `sa-workflows-orch` | Cloud Run Jobs (`ingestion`, `assessment`) | `roles/run.invoker` scoped to the 2 job resources only |
| **Ingestion Worker** (`Cloud Run Job`) | `sa-ingestion-worker` | GCS (`raw-docs`), Document AI (`eu`), Vertex AI (`europe-west4`), Cloud SQL | `roles/storage.objectViewer`, `roles/documentai.apiUser`, `roles/aiplatform.user`, `roles/cloudsql.client`, DB role `pipeline_writer_role` |
| **Assessment Worker** (`Cloud Run Job`) | `sa-assessment-worker` | Cloud SQL, Vertex AI (`europe-west4`), GKE Internal Endpoint | `roles/cloudsql.client`, `roles/aiplatform.user`, K8s/IAM token for GKE inference, DB role `pipeline_writer_role` |
| **Admin Console** (`Cloud Run`) | `sa-admin-console` | Cloud SQL, GCS (signed read URL for citations + GDPR purge), `admin-agent` | `roles/cloudsql.client`, `roles/storage.objectAdmin` (for GDPR purge), `roles/run.invoker` on `admin-agent`, DB role `admin_console_role` |
| **ADK Admin Agent** (`Cloud Run`) | `sa-admin-agent` | Cloud SQL, Vertex AI (`europe-west4`) | `roles/cloudsql.client`, `roles/aiplatform.user`, DB role **`adk_readonly_role` (`SELECT`-only)** — physically blocks prompt-injected writes |
| **GKE Inference Pod** (`GKE`) | `sa-gke-inference` (via Workload Identity) | Artifact Registry / GCS (`model-weights` bucket only) | `roles/artifactregistry.reader`, `roles/storage.objectViewer` on `model-weights` bucket only (**zero access** to supplier `raw-docs` or Cloud SQL) |

---

## 4. End-to-End Sequence Diagram: Vendor Upload → Reviewer Verdict Approval

```mermaid
sequenceDiagram
  autonumber
  actor Vendor as Vendor (InfoSec)
  participant Portal as vendor-portal (Cloud Run)
  participant GCS as Cloud Storage (europe-central2)
  participant WF as Eventarc + Cloud Workflows
  participant Ingest as ingestion-worker (Job)
  participant EUAI as Document AI (eu) & Vertex AI (europe-west4)
  participant DB as Cloud SQL (pgvector + RLS)
  participant Assess as assessment-worker (Job)
  participant GKE as GKE Open-Weight (Optional)
  actor Reviewer as Reviewer (Admin UI)
  participant ADK as ADK admin-agent (Cloud Run)

  Note over Vendor,GCS: Phase 1 — Tenant-Scoped Upload
  Vendor->>Portal: Authenticate (Identity Platform JWT: tenant_id) & request upload
  Portal->>DB: Create submission (status=UPLOADING, RLS tenant_id)
  Portal-->>Vendor: Return 15-min V4 Signed URL (tenants/{tenant_id}/...)
  Vendor->>GCS: Direct HTTPS PUT (PDF / JSON packet)

  Note over GCS,DB: Phase 2 — Event-Driven Ingestion (Parse → Embed → Index)
  GCS->>WF: OBJECT_FINALIZE event (URI + generation only, no PII)
  WF->>Ingest: Start ingestion-worker job (idempotency key)
  Ingest->>GCS: Fetch raw document
  alt Digital Text PDF / JSON
    Ingest->>Ingest: Parse locally in Warsaw (PyMuPDF, $0)
  else Scanned / Image Pages
    Ingest->>EUAI: OCR scanned pages (Document AI eu)
    EUAI-->>Ingest: Page text + layout provenance
  end
  Ingest->>EUAI: Generate embeddings (Vertex AI text-embedding-004)
  EUAI-->>Ingest: Vectors
  Ingest->>DB: Upsert chunks + vectors + {doc, page, section} (RLS tenant_id)

  Note over WF,GKE: Phase 3 — Assessment Pipeline (Retrieve → Assess → Score)
  WF->>Assess: Start assessment-worker job
  Assess->>DB: Hybrid vector search per ISO/NIST/GDPR control (RLS tenant_id)
  alt Default Backend
    Assess->>EUAI: Structured JSON assessment (Vertex AI Gemini Flash)
    EUAI-->>Assess: Verdicts + {doc, page} citations + follow-ups
  else Open-Weight Toggle
    Assess->>GKE: Structured JSON assessment (Warsaw GKE model)
    GKE-->>Assess: Verdicts + {doc, page} citations + follow-ups
  end
  Assess->>Assess: Validate JSON schema, verify citations, compute risk score
  Assess->>DB: Persist findings (status=PENDING_REVIEW)

  Note over Reviewer,ADK: Phase 4 — Human-in-the-Loop Review & Follow-Up
  Reviewer->>DB: Browse vendor findings & inspect cited source pages
  Reviewer->>ADK: "Check GDPR Art. 33 gap & draft follow-up questions"
  ADK->>DB: Read-only lookup (adk_readonly_role: SELECT only)
  ADK->>EUAI: Synthesize grounded answer + suggested draft actions
  ADK-->>Reviewer: Return cited answer + [Accept & Apply] suggestion card
  Reviewer->>DB: Override/Accept findings, click Approve (status=APPROVED + audit log)
  Reviewer-->>Reviewer: Export approved risk report & vendor follow-up list
```
