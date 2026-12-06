# Vendor Portal — Design, Data Model & Tenant Isolation

> **Builds on:** [docs/scoping.md](./scoping.md), [docs/architecture.md](./architecture.md), [ADR-0001](../adr/0001-hybrid-compute-and-auth.md), [ADR-0002](../adr/0002-cloud-sql-pgvector-with-rls.md)  
> **Service Location:** [services/vendor_portal/](../services/vendor_portal/)  
> **Runtime:** Cloud Run (`vendor-portal`, `europe-central2`, `sa-vendor-portal`, scale-to-zero)

---

## 1. Frontend & Backend Stack Choice (and Justification)

| Layer | Choice | Why (and Tradeoff vs. Alternative) |
| :--- | :--- | :--- |
| **Backend API** | **Python 3.12 + FastAPI** | Matches the existing Python codebase (`pdf_intake.py`, `rag.py`, `risk_scoring.py`, 64 unit tests), shares domain schemas with `ingestion-worker`, `assessment-worker`, and the ADK agent, has first-class Google Cloud SDKs (`google-cloud-storage`, `firebase-admin`), and generates OpenAPI docs automatically. |
| **Frontend UI** | **Modular Vanilla ES6 JS + HTML/CSS** (served as static assets from the same Cloud Run container) | Matches the existing repo's zero-build UI pattern (`review_ui/`, `risk_ui.js`), eliminates a separate Node/Next.js CI pipeline and Firebase Hosting sync for a 3-week MVP, and keeps deployment to **one slim Cloud Run container**. *Tradeoff:* Less ergonomic for complex client-side state than React/Next.js—because the API is strictly JSON/OpenAPI-first (`/api/v1/*`), swapping in a React/Next.js SPA in v2 requires zero backend changes. |
| **Auth** | **Google Cloud Identity Platform** (invite-only) | Native GCP managed auth; supports custom JWT claims (`tenant_id`, `role: "vendor"`) set only by Admins, self-signup disabled, MFA-ready, zero password-storage liability. |
| **Database** | **Cloud SQL PostgreSQL 16 + RLS** | Enforces tenant isolation at the database engine layer (`Row-Level Security`), shares one transactional store with the rest of the platform, and supports atomic GDPR Right-to-Erasure. |

---

## 2. Four-Layer Tenant Isolation (Defense-in-Depth)

A vendor must **never** view, overwrite, or infer the existence of another vendor's data—even if they manipulate URL parameters, HTTP headers, or request bodies.

1. **Layer 1 — Identity Token (`tenant_id` JWT Claim):** Every API call requires a verified Identity Platform Bearer JWT containing `tenant_id` (UUID) and `role == "vendor"`. **The API never accepts `tenant_id` from URL paths, query strings, or JSON bodies.**
2. **Layer 2 — API Authorization & Resource Ownership:** Every endpoint resolves `ctx = require_vendor_context(request)` and scopes all queries to `ctx.tenant_id`. Accessing a `submission_id` or `doc_id` belonging to another tenant returns `404 Not Found` (not `403`, preventing resource ID enumeration).
3. **Layer 3 — Storage Layer (GCS Prefix + V4 Signed URL):**
   - `vendor-portal` (`sa-vendor-portal`) constructs the exact GCS object path server-side:
     `tenants/{ctx.tenant_id}/submissions/{submission_id}/{doc_id}_{sanitized_filename}`
   - Mints a short-lived (**15-minute**) **V4 Signed URL** bound strictly to `PUT`, exact `Content-Type`, and `x-goog-content-length-range: 1,{max_bytes}`. The vendor's browser uploads directly to GCS and has zero IAM credentials to list or read any bucket path.
4. **Layer 4 — Database Layer (PostgreSQL Row-Level Security):**
   - `vendor-portal` connects as `vendor_portal_role` (non-superuser, `NOBYPASSRLS`).
   - Every transaction executes `SET LOCAL app.current_tenant_id = '<ctx.tenant_id>';`.
   - RLS policies on `submissions`, `documents`, and `follow_ups` enforce `tenant_id = current_setting('app.current_tenant_id', true)::uuid`.

---

## 3. Input Validation & Malware Scanning Hook

| Stage | Control Enforced | Reject Condition |
| :--- | :--- | :--- |
| **1. Pre-Upload Metadata Validation** | Allowlisted extensions (`.pdf`, `.json`) & exact MIME types (`application/pdf`, `application/json`); max size **25 MB**; filename sanitization (strips path traversal `../`, null bytes, control chars) | HTTP `400 Bad Request` before any Signed URL is minted |
| **2. Signed URL Upload Constraints** | V4 Signed URL locks `Content-Type` header and `x-goog-content-length-range` (1 byte – 25 MB) + 15-min TTL | GCS rejects tampered content-type or oversized payload directly at the edge |
| **3. Post-Upload Malware Scanning Hook** | `MalwareScanner` protocol invoked on upload confirmation (or Eventarc quarantine trigger) **before** `ingestion-worker` parses the file: checks magic bytes (`%PDF-` or valid JSON), EICAR/malware signatures, and PDF active-content heuristics (Free Trial default); pluggable `ClamAVCloudRunScanner` hook for production | Document transitions to `QUARANTINED` (never indexed or passed to Document AI / LLM); security alert logged |

> **FDE Tradeoff Callout (Follow-Up Visibility Gate):** External vendors can view open follow-up questions in the portal, **but only when `approved_for_vendor = TRUE`** (set exclusively when a human reviewer approves the assessment). Unapproved AI drafts, internal risk scores, and raw control verdicts are **never** exposed to the vendor portal API—preventing premature or hallucinated AI findings from leaking to suppliers.

---

## 4. Data Model (`services/vendor_portal/schema.sql`)

```mermaid
erDiagram
  VENDORS ||--o{ VENDOR_USERS : "has (1..N ready)"
  VENDORS ||--o{ SUBMISSIONS : "submits"
  SUBMISSIONS ||--o{ DOCUMENTS : "contains"
  VENDORS ||--o{ FOLLOW_UPS : "assigned to"
  SUBMISSIONS ||--o{ FOLLOW_UPS : "generated from"

  VENDORS {
    uuid id PK
    text name
    text contact_email
    text status "ACTIVE | OFFBOARDED"
    timestamptz created_at
  }

  VENDOR_USERS {
    uuid id PK
    uuid tenant_id FK
    text firebase_uid UK
    text email
    text role "vendor"
    timestamptz invited_at
  }

  SUBMISSIONS {
    uuid id PK
    uuid tenant_id FK
    text submission_type "annual | incident_update"
    int version_number
    text status "UPLOADING | PROCESSING | UNDER_REVIEW | APPROVED | FAILED"
    timestamptz created_at
  }

  DOCUMENTS {
    uuid id PK
    uuid tenant_id FK
    uuid submission_id FK
    text original_filename
    text content_type
    bigint size_bytes
    text gcs_uri
    text scan_status "PENDING_SCAN | CLEAN | QUARANTINED"
    text ingest_status "UPLOADING | UPLOADED | PARSED | INDEXED | FAILED"
    timestamptz created_at
  }

  FOLLOW_UPS {
    uuid id PK
    uuid tenant_id FK
    uuid submission_id FK
    text control_id "e.g. ISO-A.5.24 / GDPR-Art33"
    text question_text
    text priority "HIGH | MEDIUM | LOW"
    boolean approved_for_vendor "Default FALSE — HITL gate"
    text status "OPEN | ANSWERED | CLOSED"
    timestamptz created_at
  }
```
