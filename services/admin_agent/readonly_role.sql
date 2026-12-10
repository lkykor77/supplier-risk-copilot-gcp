-- Real Read-Only PostgreSQL Role for the ADK Admin Agent (adk_readonly_role)
-- Enforces SELECT-only access at the database engine layer so even prompt injection
-- cannot INSERT, UPDATE, DELETE, or TRUNCATE supplier risk records.
--
-- Usage in Cloud Shell (replace password before running):
--   CREATE ROLE adk_readonly_role LOGIN PASSWORD 'YOUR_READONLY_PASSWORD' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'adk_readonly_role') THEN
        CREATE ROLE adk_readonly_role LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public FROM adk_readonly_role;
GRANT USAGE ON SCHEMA public TO adk_readonly_role;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM adk_readonly_role;
GRANT SELECT ON
    vendors,
    submissions,
    documents,
    document_chunks,
    assessments,
    control_findings,
    follow_ups,
    review_audit_log
TO adk_readonly_role;

-- Allow SELECT on tenant-isolated tables when the agent sets app.current_tenant_id
-- (admin-agent sets app.current_tenant_id per verified RBAC vendor_id query)
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT ON TABLES TO adk_readonly_role;
