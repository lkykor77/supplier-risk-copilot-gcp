# ADR-0004: Event-Driven Ingestion Orchestration (Eventarc + Cloud Workflows) & Hybrid OCR

- **Status:** Accepted
- **Date:** 2026-12-06
- **Context:** [docs/scoping.md](../docs/scoping.md), [docs/architecture-options.md](../docs/architecture-options.md)

## Context & Problem Statement
Vendors upload heterogeneous security packets (JSON questionnaires, digital text PDFs, and ~30% scanned image PDFs, up to 25 MB / 150 pages) for annual reassessments and ad-hoc security incident updates. Processing can take 30 seconds to 10+ minutes, must never drop uploads or double-process retries, must preserve exact `{doc_id, submission_version, page_number, section_heading}` provenance for citations, and must keep Free Trial OCR costs near zero.

## Decision
1. **Direct-to-GCS Tenant-Scoped Upload:** `vendor-portal` verifies the vendor's JWT `tenant_id` claim and mints a short-lived (15-minute) **GCS V4 Signed URL** restricted to `gs://<raw-bucket>/tenants/<tenant_id>/submissions/<submission_id>/<filename>` with `Content-Type` and max-size constraints. Files never pass through app memory.
2. **Event-Driven Orchestration (`GCS -> Eventarc -> Pub/Sub -> Cloud Workflows -> Cloud Run Jobs`):**
   - GCS `OBJECT_FINALIZE` triggers **Eventarc** → **Pub/Sub** (with Dead-Letter Queue for poison pills) → **Cloud Workflows**.
   - **Cloud Workflows** orchestrates the multi-step state machine:
     1. Mark submission `PROCESSING` (idempotency check on `(submission_id, object_generation)`).
     2. Execute `ingestion-worker` (Cloud Run Job: parse/OCR → chunk with provenance → embed via Vertex AI EU `text-embedding-004` → upsert to Cloud SQL `pgvector`).
     3. Execute `assessment-worker` (Cloud Run Job: retrieve tenant-isolated chunks → run Model Router per ISO 27001 / NIST CSF / GDPR control → validate citations → compute deterministic risk score → save as `PENDING_REVIEW`).
     4. On unrecoverable failure, mark submission `FAILED`, push alert to Cloud Monitoring, and route payload to DLQ.
3. **Hybrid OCR Strategy (Cost + Residency Optimization):**
   - **Digital text PDFs & JSON (fast path, ~70% of pages):** Parsed locally inside `ingestion-worker` in `europe-central2` using **PyMuPDF (`fitz`)** (porting existing `pdf_intake.py` logic). Cost: **\$0**; data never leaves Warsaw.
   - **Scanned / low-text-density pages (~30% of pages):** Automatically routed page-by-page to **Google Cloud Document AI Enterprise OCR (`eu` multi-region endpoint)**, preserving exact page numbers and bounding-box/section structure.

## Alternatives Considered
- **Unconditional Document AI on Every Page:** Simpler code, *but* charges per page even on clean digital PDFs (~$1.50/1,000 pages) and sends 100% of document bytes out of `europe-central2` to the `eu` multi-region endpoint unnecessarily.
- **Self-Hosted Open-Source OCR (Tesseract / PaddleOCR / Docling) on GKE:** Keeps 100% of OCR in `europe-central2` at \$0 API cost, *but* lower accuracy on complex multi-column security tables/checkboxes and requires always-on CPU/GPU capacity on GKE. (Retained as the documented fallback if a customer mandates strict Warsaw-only OCR.)
- **Direct Eventarc -> Cloud Run Service (No Cloud Workflows):** Simpler for a single step, *but* harder to coordinate multi-stage ingestion → assessment retries, partial failures, and observable state transitions across long-running 10-minute scanned packets.

## Consequences & Tradeoffs
- **Positive:** Zero dropped uploads (Pub/Sub + DLQ); clear visual state machine & retry auditing in Cloud Workflows; ~70% lower OCR cost and tighter Warsaw residency via PyMuPDF fast-path while still demonstrating enterprise Document AI on scanned PDFs; Cloud Run Jobs eliminate HTTP request timeout issues.
- **Negative / Risks:** Slightly more Terraform resources (Eventarc trigger, Pub/Sub topic + DLQ, Workflows YAML, 2 Cloud Run Jobs) and a small per-step Workflows transition cost (first 5,000 internal steps/month are **free** on GCP!).
- **Mitigation:** Keep Workflows YAML concise (< 15 steps per submission, comfortably within the 5,000 free steps/month tier) and include an integration test for idempotent re-delivery of duplicate GCS events.
