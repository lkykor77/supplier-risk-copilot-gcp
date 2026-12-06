# Ingestion & RAG Pipeline — Event-Driven, Idempotent & Versioned

> **Builds on:** [docs/architecture.md](./architecture.md), [ADR-0002](../adr/0002-cloud-sql-pgvector-with-rls.md), [ADR-0004](../adr/0004-event-driven-ingestion-and-hybrid-ocr.md)  
> **Service Location:** [services/ingestion_worker/](../services/ingestion_worker/)  
> **Runtime:** Cloud Run Job (`ingestion-worker`, `europe-central2`, `sa-ingestion-worker`) orchestrated by Cloud Workflows + Eventarc/Pub/Sub (+ DLQ)

---

## 1. Event-Driven Flow, Idempotency & Retries / DLQ

```mermaid
flowchart LR
  GCS["GCS OBJECT_FINALIZE\n(URI + generation only)"] --> EV["Eventarc -> Pub/Sub\n(max_delivery=5)"]
  EV --> WF["Cloud Workflows\n(retry transient 429/503)"]
  WF --> ING["ingestion-worker (Cloud Run Job)"]
  ING -->|"1. Check idempotency key"| DB[("Cloud SQL\ningestion_runs + document_chunks")]
  ING -->|"2. Parse / Hybrid OCR"| OCR["PyMuPDF (Warsaw)\nor Document AI (eu)"]
  ING -->|"3. Detect / Redact"| SDP["Sensitive Data Protection\n(Cloud DLP eu)"]
  ING -->|"4. Page+Section Chunk"| CHK["Page-Bounded Chunker"]
  ING -->|"5. Embed"| EMB["Vertex AI Embeddings\n(europe-west4)"]
  ING -->|"6. Atomic Upsert"| DB
  EV -.->|"Exhausted retries or permanent error"| DLQ["Pub/Sub DLQ\n+ Monitoring Alert"]
```

### Idempotency Guarantee
Every ingestion run is uniquely keyed by:
```
(tenant_id, document_id, gcs_generation, index_version)
```
- **Duplicate GCS/Pub/Sub delivery:** If `ingestion_runs` already records `status = 'SUCCEEDED'` for that 4-tuple, the worker exits immediately with `SKIPPED_IDEMPOTENT` (zero duplicate chunks, zero wasted OCR/embedding tokens).
- **Partial failure retry:** Chunk writes execute inside a **single PostgreSQL transaction** (`DELETE` any stale chunks for that exact 4-tuple → bulk `INSERT` new chunks → `UPDATE ingestion_runs SET status = 'SUCCEEDED'`), so retries never leave half-indexed documents.

### Retry & Dead-Letter Queue (DLQ) Semantics
| Error Class | Examples | Handling |
| :--- | :--- | :--- |
| **Transient (Retryable)** | Document AI `429`/`503`, Vertex AI quota spike, Cloud SQL connection reset | Exponential backoff in Cloud Workflows (10s → 30s → 90s → 240s, max 5 attempts) |
| **Permanent (Non-Retryable)** | Quarantined document, encrypted/corrupt PDF, unsupported MIME, empty payload | Fail fast (`status = 'FAILED'`), publish error metadata (no PII!) to `supplier-risk-ingestion-dlq`, trigger Cloud Monitoring alert |

---

## 2. Sensitive Data Protection (SDP) — FDE Tradeoff Analysis

- **The Risk:** Supplier security packets occasionally contain unintended personal data or secrets (employee phone numbers, IBANs on invoices, personal national IDs, accidentally pasted API keys or private keys).
- **The Interview Trap (Over-Redaction):** Blindly redacting *every* `EMAIL_ADDRESS` breaks security controls like `BUYER-01` (*"The supplier identifies a security contact"*, e.g., `security@vendor.eu`) and GDPR Art. 37 (DPO contact).
- **Our Policy:**
  - **Always redact:** `CREDIT_CARD_NUMBER`, `IBAN_CODE`, `POLAND_PESEL` / national IDs, `PHONE_NUMBER`, `API_KEY` / `PRIVATE_KEY` / `AUTH_TOKEN` → replaced with typed tokens (`[REDACTED:API_KEY]`, `[REDACTED:PHONE_NUMBER]`).
  - **Selective allowlist:** Functional corporate security/privacy addresses (`security@`, `dpo@`, `privacy@`, `infosec@`, `cert@`) are **preserved**; personal employee emails are redacted as `[REDACTED:PERSONAL_EMAIL]`.
  - **Audit without leaking PII:** Only counts per infoType (`{"API_KEY": 1, "PHONE_NUMBER": 2}`) are saved in `ingestion_runs.redaction_summary`—never the original sensitive values.

---

## 3. Versioned Indexes & Zero-Downtime Re-Indexing

Changing the chunk size/overlap or switching embedding models (e.g., `text-embedding-004` → `gemini-embedding-001`) invalidates vector geometry. Rather than wiping the live table:

1. Register a new `index_version` row in `index_versions` (e.g., `v2_chunk512_ov64_gemini-embedding-001_768`, `is_active = FALSE`).
2. Trigger a Cloud Run Job backfill (`reindex_tenant_documents`) reading raw docs from GCS and writing new chunks tagged with `index_version = 'v2_...'` alongside existing `v1` chunks.
3. Run offline retrieval evaluation (`rag_eval.py`) against `v2` before exposing it to reviewers.
4. Atomically flip `is_active = TRUE` on `v2` (and `FALSE` on `v1`) in a single transaction.
5. Garbage-collect `v1` chunks after a 7-day rollback window.

---

## 4. Chunking, Provenance Traceability & Per-Vendor Retrieval

- **Page-Bounded Chunking:** Chunks **never cross page boundaries**, guaranteeing that every retrieved chunk maps unambiguously to a single `(document_id, source_filename, page_number)` citation.
- **Section Heading Inheritance:** Heading detection (`1.2 Incident Response`, `Section 4: Access Control`, Markdown `#`/`##`, or ALL-CAPS policy headers) attaches `section_heading` to every chunk under that section, even across consecutive pages.
- **Per-Vendor Isolation on Retrieval:** Every vector similarity query enforces **both** an explicit SQL predicate (`WHERE tenant_id = $1 AND index_version = $2`) **and** PostgreSQL **Row-Level Security (`FORCE ROW LEVEL SECURITY`)**. Cross-vendor leakage during retrieval is impossible.
