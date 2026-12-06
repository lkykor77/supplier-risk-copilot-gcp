-- Assessment Findings & Immutable Reviewer Audit Log Schema (PostgreSQL 16 + RLS)
-- Region: europe-central2 (Cloud SQL)
-- Extends services/vendor_portal/schema.sql and services/ingestion_worker/schema.sql

CREATE TABLE IF NOT EXISTS assessments (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    submission_id       UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    model_provider      TEXT NOT NULL,
    model_name          TEXT NOT NULL,
    prompt_version      TEXT NOT NULL,
    index_version       TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
                        CHECK (status IN ('PENDING_REVIEW', 'FINALIZED')),
    overall_risk_score  NUMERIC(5,2) NOT NULL DEFAULT 0,
    confirmed_gap_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    uncertainty_score   NUMERIC(5,2) NOT NULL DEFAULT 0,
    finalized_by        TEXT,
    finalized_at        TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS control_findings (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    assessment_id           UUID NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    tenant_id               UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    control_id              TEXT NOT NULL,
    iso_27001_ref           TEXT NOT NULL,
    nist_csf_ref            TEXT NOT NULL,
    gdpr_ref                TEXT NOT NULL DEFAULT '',
    verdict                 TEXT NOT NULL
                            CHECK (verdict IN ('met', 'partially_met', 'not_met', 'insufficient_evidence')),
    rationale               TEXT NOT NULL,
    risk_score              NUMERIC(5,2) NOT NULL,
    confidence              NUMERIC(4,3) NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    citations_json          JSONB NOT NULL DEFAULT '[]'::jsonb,
    suggested_follow_ups    JSONB NOT NULL DEFAULT '[]'::jsonb,
    review_status           TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
                            CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'EDITED', 'REJECTED')),
    reviewed_by             TEXT,
    reviewer_note           TEXT NOT NULL DEFAULT '',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (assessment_id, control_id)
);

-- Append-only immutable audit log for every human review & finalization action
CREATE TABLE IF NOT EXISTS review_audit_log (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    assessment_id   UUID NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    finding_id      UUID REFERENCES control_findings(id) ON DELETE SET NULL,
    actor_id        TEXT NOT NULL,
    action          TEXT NOT NULL CHECK (action IN ('APPROVE_FINDING', 'EDIT_FINDING', 'REJECT_FINDING', 'FINALIZE_ASSESSMENT')),
    before_state    JSONB NOT NULL DEFAULT '{}'::jsonb,
    after_state     JSONB NOT NULL DEFAULT '{}'::jsonb,
    reason          TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Enforce tenant isolation via RLS
ALTER TABLE assessments      ENABLE ROW LEVEL SECURITY;
ALTER TABLE control_findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE review_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE assessments      FORCE ROW LEVEL SECURITY;
ALTER TABLE control_findings FORCE ROW LEVEL SECURITY;
ALTER TABLE review_audit_log FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_assessments ON assessments
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
CREATE POLICY tenant_isolation_findings ON control_findings
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
CREATE POLICY tenant_isolation_audit ON review_audit_log
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
