# ADR-0001: Hybrid Compute Hosting (Cloud Run + Scale-to-Zero GKE) & Auth Boundary

- **Status:** Accepted
- **Date:** 2026-12-06
- **Context:** [docs/scoping.md](../docs/scoping.md), [docs/architecture-options.md](../docs/architecture-options.md)

## Context & Problem Statement
We need to host two user-facing web applications (`vendor-portal` for external suppliers and `admin-console` for internal reviewers/admins), background ingestion/assessment workers, an ADK agent service, and an open-weight model serving showcase—all within `europe-central2` (Warsaw), with strict tenant isolation, least-privilege IAM, and **un-upgraded GCP Free Trial limits** (\$300 / 90 days, `0` GPUs, ≤ 8 vCPUs/region).

## Decision
1. **Separate Cloud Run Services for Applications & Workers (`europe-central2`):**
   - Deploy `vendor-portal`, `admin-console`, and `admin-agent` as **distinct Cloud Run services**, each with its own dedicated IAM Service Account and zero shared runtime permissions.
   - Deploy `ingestion-worker` and `assessment-worker` as **Cloud Run Jobs** (supports up to 60-minute execution for large scanned packets without HTTP timeout risk).
2. **Isolated Single-Zone GKE Cluster Strictly for Open-Weight Model Serving:**
   - Provision a dedicated **zonal GKE Standard** cluster (`europe-central2-a`) in an optional Terraform module (`infra/gke-inference/`). The first zonal GKE cluster incurs **\$0 cluster management fee**, and its CPU inference node pool (`e2-standard-4`, 4 vCPUs) scales to `0` when idle.
3. **Authentication & Authorization Boundary:**
   - **External Vendors:** **Identity Platform** with self-signup disabled (invite-only). Admins create vendor accounts and attach immutable custom JWT claims (`tenant_id`, `role: "vendor"`).
   - **Internal Reviewers & Admins:**
     - *Production enterprise pattern:* **Identity-Aware Proxy (IAP)** in front of `admin-console` via an External HTTPS Load Balancer, authenticating corporate Google Workspace / Cloud Identity users with zero custom auth code.
     - *Portfolio Free Trial adaptation:* Because an External HTTPS Load Balancer costs ~\$18/mo always-on and IAP requires a Cloud Identity / Google Workspace org, the Free Trial deployment authenticates internal users via **Identity Platform** with `role: "reviewer" | "admin"` + MFA, while keeping the IAP Load Balancer parameterized in Terraform (`enable_iap_lb = false`) for one-flag enterprise enablement.

## Alternatives Considered
- **Firebase Hosting / Firebase App Hosting:** Great DX for static/Next.js frontends, but splits deployment pipelines and IAM models across Firebase and GCP Terraform, and still requires Cloud Run for Python backend/worker logic.
- **All-in GKE (Hosting UIs, workers, and LLM on Kubernetes):** Adds cluster ops, ingress/Gateway management, and always-on node costs (~4–8 vCPUs continuously) that eat into the Free Trial 8 vCPU limit for a workload averaging 1–2 assessments/day.
- **Single Monolithic Cloud Run Service (Vendor + Admin together):** Violates defense-in-depth; a routing bug or misconfigured middleware in a shared container could expose internal admin routes or cross-tenant data to external vendors.

## Consequences & Tradeoffs
- **Positive:** Scale-to-zero economics (\$0 idle for Cloud Run services and scaled-down GKE pool); crisp blast-radius isolation between external vendor traffic and internal admin traffic; clean Terraform separation (`infra/core` vs `infra/gke-inference`).
- **Negative / Risks:** Cold starts on Cloud Run (~1–3s for Python containers) and slow warm-up (~2–3 min) when scaling the GKE node pool from `0 -> 1` for a demo.
- **Mitigation:** Keep container images slim (distroless/slim Python, pre-built wheels); warm the GKE node pool 5 minutes before a live interview demo via a single script (`scripts/demo-up.sh`).
