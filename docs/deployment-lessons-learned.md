# Deployment Postmortem & Lessons Learned (First Live GCP Rollout)

> **Environment:** `dev` (`europe-central2` Warsaw) — Un-upgraded GCP Free Trial (\$300 / 90d, `0` GPUs)  
> **Outcome:** Full stack provisioned cleanly via Terraform (`Apply complete!`) — Artifact Registry, 3 Cloud Run containers/jobs, GCS `raw-docs`, Cloud SQL PostgreSQL 16 (`db-f1-micro`), Pub/Sub DLQ, 7 least-privilege Service Accounts, and Cloud Monitoring Alerts.

---

## Real Challenges Hit & How They Were Solved

| # | Challenge / Error | Root Cause | How I Fixed It | FDE Interview Lesson |
| :--- | :--- | :--- | :--- | :--- |
| **1** | **CI Gate Failed on `terraform fmt -check`** | Minor `=` alignment mismatch in `infra/gke-inference/main.tf`; CD jobs also needed gating before GCP WIF secrets existed | Aligned HCL attributes and gated `build-and-push` on `vars.GCP_PROJECT_ID != ''` → CI turned 100% green | Enforce formatting + offline eval gates on every PR; decouple PR verification from environment-bound CD |
| **2** | **GCP Free Trial Signup Blocked (`[OR_BACR2_59]`) & `0` GPU Quota** | Google Payments automated risk check rejected initial profile; un-upgraded Free Trial enforces `0` GPUs and ≤ 8 vCPUs | Activated Free Trial on a clean account, immediately set \$25/\$50/\$100 Billing Alerts, and designed around Free Trial quotas (`enable_gpu_node_pool = false`) | Real enterprise customers hit billing/quota blockers too — design FinOps guardrails and quota-resilient architectures *before* `terraform apply` |
| **3** | **Cloud Shell Drift (`terraform` Missing + Paste Stripping `$`)** | Cloud Shell removed pre-installed `terraform`, and browser paste stripped `$` variables & `\` continuations | Installed pinned `terraform 1.9.8` to `/usr/local/bin` and ran explicit, deterministic build/push commands | Never rely on implicit workstation/Cloud Shell tooling — pin tool versions in CI/CD and scripts |
| **4** | **Greenfield API Bootstrap Error (`403 Cloud Resource Manager Disabled`)** | Brand-new GCP projects start with `cloudresourcemanager` and `serviceusage` disabled — Terraform can't enable APIs without them | Bootstrapped core APIs via `gcloud services enable`, created Artifact Registry via targeted apply, pushed images, then ran full `terraform apply` | Always separate **project bootstrap** (Resource Manager, Service Usage, Artifact Registry) from the main application Terraform stack |
| **5** | **Monorepo Docker Build Context Bug (Caught Pre-Deploy)** | `admin-agent` imports shared modules (`services/assessment_worker`, `ingestion_worker`, `prompts/`), which were omitted when building from `services/admin_agent` alone | Standardized all 3 Dockerfiles + GitHub Actions to build from repo root (`.`) and set `dev` `PORTAL_MODE=demo` for instant UI testing | In Python monorepos, build from repo root (or publish shared schemas as a wheel) and verify container imports before Cloud Run deploy |
| **6** | **Cloud SQL `400 Invalid Tier (db-f1-micro) for ENTERPRISE_PLUS`** | Terraform `google` provider v6 changed Cloud SQL's default `edition` to the expensive `ENTERPRISE_PLUS` tier | Explicitly pinned `edition = "ENTERPRISE"` in `infra/core/main.tf` to stay on `db-f1-micro` (pauseable to \$0/hr when idle) | Never rely on implicit Terraform provider defaults for cost-sensitive resources — always pin `edition`, `tier`, and `availability_type` explicitly |

---

## How to Frame This in a Google Cloud FDE Interview (30-Second Story)
> *"When I deployed this from scratch onto a fresh EU Free Trial project, I hit the exact real-world friction FDEs see with customers: greenfield API bootstrapping (`cloudresourcemanager` chicken-and-egg), a Terraform Google provider v6 default change that tried to provision Cloud SQL `ENTERPRISE_PLUS` instead of `ENTERPRISE` (`db-f1-micro`), a monorepo Docker build-context gap for shared ADK tools, and strict Free Trial `0` GPU quotas. Fixing each one hardened the Terraform modules, Dockerfiles, and CI/CD pipeline so a clean `dev` environment now stands up reproducibly in `europe-central2` within a \$300 credit envelope."*
