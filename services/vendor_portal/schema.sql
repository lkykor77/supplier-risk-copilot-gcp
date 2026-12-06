-- Vendor Portal & Core Tenant Schema (PostgreSQL 16 + Row-Level Security)
-- Region: europe-central2 (Cloud SQL)
-- Enforces strict tenant isolation at the database engine layer.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

-- ---------------------------------------------------------------------------
-- 1. Tenants (Vendors) & Multi-User-Ready Vendor Accounts
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS vendors (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL,
    contact_email   TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'ACTIVE'
                    CHECK (status IN ('ACTIVE', 'SUSPENDED', 'OFFBOARDED')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS vendor_users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    firebase_uid    TEXT NOT NULL UNIQUE,
    email           TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'vendor' CHECK (role = 'vendor'),
    invited_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_vendor_users_tenant ON vendor_users(tenant_id);

-- ---------------------------------------------------------------------------
-- 2. Submissions (Annual Reassessment & Incident Evidence Updates)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS submissions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    submission_type TEXT NOT NULL CHECK (submission_type IN ('annual', 'incident_update')),
    version_number  INTEGER NOT NULL DEFAULT 1,
    notes           TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'UPLOADING'
                    CHECK (status IN ('UPLOADING', 'PROCESSING', 'UNDER_REVIEW', 'APPROVED', 'FAILED')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_submissions_tenant ON submissions(tenant_id, created_at DESC);

-- ---------------------------------------------------------------------------
-- 3. Uploaded Documents (Metadata, GCS URI, Malware Scan & Ingest Status)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS documents (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    submission_id       UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    original_filename   TEXT NOT NULL,
    content_type        TEXT NOT NULL CHECK (content_type IN ('application/pdf', 'application/json')),
    size_bytes          BIGINT NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 26214400),
    gcs_uri             TEXT NOT NULL UNIQUE,
    scan_status         TEXT NOT NULL DEFAULT 'PENDING_SCAN'
                        CHECK (scan_status IN ('PENDING_SCAN', 'CLEAN', 'QUARANTINED', 'SCAN_ERROR')),
    scan_detail         TEXT NOT NULL DEFAULT '',
    ingest_status       TEXT NOT NULL DEFAULT 'UPLOADING'
                        CHECK (ingest_status IN ('UPLOADING', 'UPLOADED', 'PARSED', 'INDEXED', 'FAILED')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_documents_tenant_sub ON documents(tenant_id, submission_id);

-- ---------------------------------------------------------------------------
-- 4. Follow-Up Questions (Only exposed to vendor when approved_for_vendor = TRUE)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS follow_ups (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    submission_id       UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    control_id          TEXT NOT NULL,
    question_text       TEXT NOT NULL,
    priority            TEXT NOT NULL DEFAULT 'MEDIUM' CHECK (priority IN ('HIGH', 'MEDIUM', 'LOW')),
    approved_for_vendor BOOLEAN NOT NULL DEFAULT FALSE,
    status              TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ANSWERED', 'CLOSED')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_follow_ups_tenant_open
    ON follow_ups(tenant_id, approved_for_vendor, status);

-- ---------------------------------------------------------------------------
-- 5. Row-Level Security (RLS) — Hard Tenant Isolation at the DB Layer
-- ---------------------------------------------------------------------------
ALTER TABLE vendor_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE submissions  ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents    ENABLE ROW LEVEL SECURITY;
ALTER TABLE follow_ups   ENABLE ROW LEVEL SECURITY;

-- Force RLS even for table owners unless explicitly bypassed by admin role
ALTER TABLE vendor_users FORCE ROW LEVEL SECURITY;
ALTER TABLE submissions  FORCE ROW LEVEL SECURITY;
ALTER TABLE documents    FORCE ROW LEVEL SECURITY;
ALTER TABLE follow_ups   FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_vendor_users ON vendor_users
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE POLICY tenant_isolation_submissions ON submissions
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE POLICY tenant_isolation_documents ON documents
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

-- Vendors can ONLY read follow-ups that belong to them AND were approved by a human reviewer
CREATE POLICY tenant_isolation_follow_ups ON follow_ups
    USING (
        tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        AND approved_for_vendor = TRUE
    );
