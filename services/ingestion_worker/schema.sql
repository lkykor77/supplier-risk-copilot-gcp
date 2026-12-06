-- Ingestion & Versioned RAG Schema (PostgreSQL 16 + pgvector + RLS)
-- Region: europe-central2 (Cloud SQL)
-- Extends services/vendor_portal/schema.sql

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

-- ---------------------------------------------------------------------------
-- 1. Versioned Index Registry (Zero-Downtime Re-Indexing)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS index_versions (
    index_version       TEXT PRIMARY KEY,
    chunk_size_chars    INTEGER NOT NULL,
    chunk_overlap_chars INTEGER NOT NULL,
    embedding_model     TEXT NOT NULL,
    embedding_dim       INTEGER NOT NULL,
    is_active           BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Ensure at most one active index version at any time
CREATE UNIQUE INDEX IF NOT EXISTS idx_index_versions_single_active
    ON index_versions(is_active) WHERE is_active = TRUE;

-- ---------------------------------------------------------------------------
-- 2. Idempotent Ingestion Runs (Tracks GCS Generation + SDP Summary)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ingestion_runs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    submission_id       UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    document_id         UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    gcs_generation      TEXT NOT NULL,
    index_version       TEXT NOT NULL REFERENCES index_versions(index_version),
    status              TEXT NOT NULL DEFAULT 'RUNNING'
                        CHECK (status IN ('RUNNING', 'SUCCEEDED', 'FAILED')),
    page_count          INTEGER NOT NULL DEFAULT 0,
    chunk_count         INTEGER NOT NULL DEFAULT 0,
    ocr_pages_count     INTEGER NOT NULL DEFAULT 0,
    redaction_summary   JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_message       TEXT NOT NULL DEFAULT '',
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at        TIMESTAMPTZ,
    UNIQUE (tenant_id, document_id, gcs_generation, index_version)
);

CREATE INDEX IF NOT EXISTS idx_ingestion_runs_tenant
    ON ingestion_runs(tenant_id, document_id, index_version);

-- ---------------------------------------------------------------------------
-- 3. Document Chunks & Embeddings (Full File + Page + Section Traceability)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS document_chunks (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    submission_id       UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    document_id         UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    gcs_uri             TEXT NOT NULL,
    gcs_generation      TEXT NOT NULL,
    source_filename     TEXT NOT NULL,
    index_version       TEXT NOT NULL REFERENCES index_versions(index_version),
    page_number         INTEGER NOT NULL CHECK (page_number >= 1),
    section_heading     TEXT NOT NULL DEFAULT '',
    chunk_index         INTEGER NOT NULL CHECK (chunk_index >= 0),
    char_start          INTEGER NOT NULL CHECK (char_start >= 0),
    char_end            INTEGER NOT NULL CHECK (char_end >= char_start),
    extraction_method   TEXT NOT NULL CHECK (extraction_method IN ('pymupdf', 'document_ai_eu', 'json_parser', 'text_parser')),
    content             TEXT NOT NULL,
    content_sha256      TEXT NOT NULL,
    redacted            BOOLEAN NOT NULL DEFAULT FALSE,
    embedding           vector(768) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, document_id, gcs_generation, index_version, chunk_index)
);

-- Composite B-tree for fast tenant + version + submission pre-filtering
CREATE INDEX IF NOT EXISTS idx_chunks_tenant_version_sub
    ON document_chunks(tenant_id, index_version, submission_id);

-- HNSW cosine similarity index for pgvector retrieval
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw
    ON document_chunks USING hnsw (embedding vector_cosine_ops);

-- ---------------------------------------------------------------------------
-- 4. Row-Level Security (RLS) on Ingestion & Chunk Tables
-- ---------------------------------------------------------------------------
ALTER TABLE ingestion_runs  ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;

ALTER TABLE ingestion_runs  FORCE ROW LEVEL SECURITY;
ALTER TABLE document_chunks FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_ingestion_runs ON ingestion_runs
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE POLICY tenant_isolation_document_chunks ON document_chunks
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
