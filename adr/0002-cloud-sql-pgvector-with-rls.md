# ADR-0002: Unified Operational & Vector Store with Cloud SQL (`pgvector`) + Row-Level Security

- **Status:** Accepted
- **Date:** 2026-12-06
- **Context:** [docs/scoping.md](../docs/scoping.md), [docs/architecture-options.md](../docs/architecture-options.md)

## Context & Problem Statement
The platform must store both:
1. **Transactional relational data:** tenants (vendors), versioned submissions (`annual` / `incident_update`), per-control assessment findings, deterministic risk scores, human review states (`PENDING_REVIEW` / `APPROVED`), and immutable audit logs.
2. **RAG embeddings & provenance metadata:** document chunks with `{tenant_id, doc_id, submission_version, page_number, section_heading, embedding_vector}`.

Hard constraints require **strict tenant isolation**, **atomic GDPR Right-to-Erasure**, **`europe-central2` residency**, and **Free Trial cost discipline**.

## Decision
Use **Cloud SQL for PostgreSQL 16 with the `pgvector` extension** in `europe-central2` (`db-f1-micro` for portfolio demo; `db-custom-2-8192` + HA for production) as the **single unified operational and vector store**, enforcing **PostgreSQL Row-Level Security (RLS)** on every tenant-scoped table (`submissions`, `documents`, `chunks`, `assessments`, `findings`).

Every database session serving a vendor request executes `SET LOCAL app.current_tenant_id = '<tenant_id>';` inside a transaction; RLS policies (`USING (tenant_id = current_setting('app.current_tenant_id')::uuid)`) make cross-tenant reads or vector similarity matches **mathematically impossible at the database engine layer**, even if an application developer forgets a `WHERE` clause.

## Alternatives Considered
1. **Vertex AI Vector Search + Firestore:**
   - *Rejected for MVP:* Always-on Index Endpoint costs ~\$70+/mo minimum even for 200 vendors (~100k chunks total—trivial for `pgvector` HNSW!). Splits data across two engines, breaking transactional consistency and turning GDPR Right-to-Erasure into a fragile distributed deletion workflow.
2. **Vertex AI RAG Engine:**
   - *Rejected for MVP:* Fast to prototype, but offers less control over custom provenance schemas (`submission_version`, exact `page_number` + `section_heading` citation verification), runs outside `europe-central2` (`europe-west4`/`europe-west1`), and still requires a separate operational DB for HITL workflow and audit logs.
3. **AlloyDB for PostgreSQL (`pgvector` + ScaNN):**
   - *Rejected for Free Trial / MVP:* Best-in-class enterprise Postgres vector performance (Google ScaNN index), *but* minimum instance costs ~\$200+/mo and consumes 2+ vCPUs continuously. **Migration path:** Because AlloyDB is 100% PostgreSQL wire-compatible, migrating from Cloud SQL to AlloyDB at >5,000 vendors / >10M chunks requires zero application code changes!
4. **BigQuery Vector Search:**
   - *Rejected:* Designed for batch analytical workloads, not low-latency transactional HITL review mutations, row-level locking, or sub-second RLS-enforced portal queries.

## Consequences & Tradeoffs
- **Positive:** One database to secure, back up, and monitor in `europe-central2`; single-transaction GDPR Right-to-Erasure (`DELETE FROM tenants WHERE id = $1` cascades to chunks, embeddings, and findings); hybrid SQL metadata + vector search (`WHERE tenant_id = ... AND submission_version = ... ORDER BY embedding <=> $query LIMIT k`); DB-enforced RLS defense-in-depth; low cost (~\$10/mo on `db-f1-micro`, or \$0 when stopped between demos).
- **Negative / Risks:** `pgvector` HNSW index memory scales with chunk count; `db-f1-micro` (614 MB RAM) is only suitable for demo scale (~5–20 vendors / <50k chunks), not 200+ production vendors under concurrent load.
- **Mitigation:** Size Cloud SQL via a Terraform variable (`db_tier = "db-f1-micro"` for Free Trial demo; `"db-custom-2-8192"` for 200-vendor production; AlloyDB ScaNN for enterprise scale >10M chunks).
