# Delivery, SLOs, Kill Switch & One-Page Incident Runbook

> **Infrastructure:** [infra/core/](../infra/core/), [infra/environments/dev/](../infra/environments/dev/), [infra/environments/prod/](../infra/environments/prod/)  
> **CI/CD Pipeline:** [.github/workflows/ci-cd.yml](../.github/workflows/ci-cd.yml)

---

## 1. Delivery Setup & Environment Isolation

- **Separate GCP Projects (`dev` vs. `prod`):** Strict IAM, billing, Terraform state, and Cloud SQL isolation between `supplier-risk-copilot-dev` (Free Trial safe: `db-f1-micro`, `0` GPUs, scale-to-0) and `supplier-risk-copilot-prod` (Regional HA Cloud SQL, deletion protection, optional L4 GPU pool).
- **Keyless CI/CD (GitHub Actions + Workload Identity Federation):** Zero static Service Account JSON keys in GitHub Secrets. Every PR must pass unit tests + `python -m evals.run_ci_eval` (50-pair retrieval + grounding + 20-case agent regression gate) + `terraform fmt -check` before merge.
- **Canary Rollout for Model / Prompt Changes:** New revisions deploy with `--no-traffic` and a `canary-<sha>` tag, receive **10% traffic** (`gcloud run services update-traffic`), and are monitored for 24h on schema-retry rate, `insufficient_evidence` ratio, and p95 latency before promotion to 100% (or instant rollback to `LATEST_STABLE`).

---

## 2. AI Kill Switch ("Human-Only Review" Fallback)

If the LLM backend degrades, hallucinates after a model update, or faces an active prompt-injection wave, flip the kill switch in **< 10 seconds**—ingestion, OCR, and the Admin UI stay 100% online while AI verdict generation is bypassed:

```bash
# Activate kill switch (routes parsed packets directly to HUMAN_ONLY_REVIEW, skips LLM calls)
gcloud run jobs update assessment-worker \
  --region=europe-central2 \
  --update-env-vars=AI_ASSESSMENT_KILL_SWITCH=true

gcloud run services update admin-agent \
  --region=europe-central2 \
  --update-env-vars=AI_ASSESSMENT_KILL_SWITCH=true
```
- **Behavior when active:** `assessment-worker` creates `PENDING_REVIEW` placeholder findings with `verdict = "insufficient_evidence"` and `rationale = "AI kill switch active — manual human review required"`, preserving the reviewer UI and audit log without blocking vendor onboarding.

---

## 3. Service Level Objectives (SLOs) & Alerting

| SLI | SLO Target | Alert Trigger (Cloud Monitoring) |
| :--- | :--- | :--- |
| **Vendor Portal & Admin API Availability** | **99.5%** (EU business hours 07:00–20:00 CET) | 5xx error rate > 2% over 5 min |
| **Async Ingestion + Assessment Latency** | **95% of ≤ 50-page packets < 5 min** | `ingestion/duration_ms` p95 > 180s for 10 min |
| **ADK Admin Agent Chat TTFT** | **95% < 3.0 s** | p95 TTFT > 5s over 10 min |
| **Pipeline Durability (DLQ)** | **0 unacknowledged DLQ messages** | `supplier-risk-ingestion-dlq` publish count > 0 (immediate alert) |
| **AI Quality / Grounding Health** | **Schema retry rate < 5%** | `assessment/schema_retry_rate` > 10% over 15 min |
| **Free Trial / FinOps Guardrail** | **≤ \$300 / 90d credits** | Billing alerts at **\$25 / \$50 / \$100** |

---

## 4. One-Page Incident Runbook (Top 3 Likely Incidents)

### Incident 1 — Vertex AI EU Outage (`429`/`503`) or Sudden Hallucination / Schema-Retry Spike
1. **Detect:** Cloud Monitoring alert on `assessment/schema_retry_rate > 10%` or Workflows `429`/`503` retries.
2. **Stabilize (< 2 min):**
   - If caused by a recent prompt/model canary: roll back immediately:  
     `gcloud run services update-traffic admin-agent --region=europe-central2 --to-revisions=<PREVIOUS_STABLE>=100`
   - If Vertex AI EU is degraded: either activate the **AI Kill Switch** (`AI_ASSESSMENT_KILL_SWITCH=true` → human-only review) OR fail over to the Warsaw GKE backend (`MODEL_BACKEND=gke_cpu_ollama` / `gke_vllm`).
3. **Recover & Postmortem:** Replay failed submissions from the DLQ once Vertex AI recovers; add the failing document pattern to `evals/datasets/` so CI catches it permanently.

### Incident 2 — Ingestion Dead-Letter Queue (`supplier-risk-ingestion-dlq`) Non-Zero
1. **Detect:** Alert `Supplier Risk — Ingestion DLQ Non-Empty` fires.
2. **Triage (< 5 min):** Pull DLQ metadata (`tenant_id`, `submission_id`, `document_id`, `stage`, `error_code` — zero raw PII):  
   `gcloud pubsub subscriptions pull supplier-risk-ingestion-dlq-sub --limit=5`
   - **Corrupt / Password-Protected / Quarantined PDF (`400`):** Confirm `documents.ingest_status = 'FAILED'` in Cloud SQL, ack the poison message, and notify the vendor contact to re-upload a valid unencrypted PDF.
   - **Transient Infra Error (`503` / Cloud SQL timeout):** Verify Cloud SQL & Document AI EU health, then re-trigger the Cloud Workflows execution using the same idempotent `(document_id, gcs_generation)` payload.
3. **Verify:** Confirm DLQ depth returns to `0` and submission status advances to `UNDER_REVIEW`.

### Incident 3 — Suspected Prompt Injection Wave or Unauthorized Cross-Tenant Access Probe
1. **Detect:** Spike in `agent/tool_errors` (`AccessDeniedError`), unusual `404` enumeration on `vendor-portal`, or suspicious PDF text flagged by reviewer/Model Armor.
2. **Contain (< 5 min):**
   - Revoke suspect Identity Platform refresh tokens immediately (`firebase_admin.auth.revoke_refresh_tokens(uid)`).
   - If an active prompt-injection wave targets assessments, enable `AI_ASSESSMENT_KILL_SWITCH=true`.
3. **Investigate & Verify Containment:**
   - Query Cloud Audit Logs + `review_audit_log` for the suspect `actor_id` / `tenant_id`.
   - Confirm PostgreSQL **RLS (`FORCE ROW LEVEL SECURITY`)** and **`adk_readonly_role` (`SELECT`-only)** prevented any cross-tenant reads or unauthorized verdict mutations.
   - Document findings in GDPR Art. 33 breach register (if any personal data exposure occurred, 72-hour supervisory notification clock applies).
