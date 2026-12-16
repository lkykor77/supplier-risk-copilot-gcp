# 5-Minute Live Interview Demo Script

> **Goal:** Walk a hiring manager or Google Cloud FDE interviewer through the **live deployed system in `europe-central2` (Warsaw)** — from supplier upload to sovereign Gemma 3 4B assessment, HITL review, and grounded AI Agent chat — in 5 crisp minutes.

---

## Pre-Demo Prep (5 Minutes Before Interview)
1. Wake Cloud SQL if paused:
   ```bash
   gcloud sql instances patch supplier-risk-pg-dev --activation-policy=ALWAYS --project=<YOUR_GCP_PROJECT_ID>
   ```
2. Open 3 browser tabs:
   - **Tab 1:** Live **Vendor Portal** (`vendor_portal_url`)
   - **Tab 2:** Live **Admin Review Console** (`admin_console_url`)
   - **Tab 3:** GitHub repo [README.md](../README.md) + green **GitHub Actions** CI tab
3. Have [examples/nordiccloud_security_packet_2026.pdf](../examples/nordiccloud_security_packet_2026.pdf) ready on your desktop.

---

## Minute 0:00 – 0:45 | Problem, Architecture & Why Cloud (`README.md`)
- **Say:** *"This started as a local LM Studio prototype because supplier security policies are confidential. Redesigning it on Google Cloud (`europe-central2` Warsaw) meant preserving that confidentiality while adding 4-layer tenant isolation, PostgreSQL Row-Level Security, deterministic risk scoring, and strict FinOps."*
- **Highlight one real war story:** *"When late-2026 Free Trial policy excluded Vertex AI Gemini, our `ModelRouter` let me pivot cleanly to a private, IAM-authenticated **Google Gemma 3 4B** Cloud Run service in Warsaw — 100% EU-sovereign, scale-to-zero \$0 idle, zero code rewrite in the assessment engine."*

## Minute 0:45 – 2:15 | Live Supplier Upload & Per-Control Streaming (Tab 1: Vendor Portal)
1. Sign in with your rotated tenant-scoped Vendor A token (via `gcloud run services proxy` or local offline run).
2. Select `Annual Reassessment` and upload `nordiccloud_security_packet_2026.pdf`.
3. **Narrate while the live `%` progress bar & ETA stream:**
   - **< 1s:** File-type validation + basic PDF heuristics return `CLEAN`, tenant-prefixed V4 Signed URL minted, PyMuPDF parses pages in `europe-central2`, selective SDP redacts secrets/personal emails while keeping `security@` & `dpo@`.
   - **Per-control streaming (`CTL-01`..`CTL-07`):** *"Originally the single synchronous 7-control request exceeded our configured 300s Cloud Run request timeout. Rather than raising it (Cloud Run supports up to 60 min), I split the work into idempotent per-control requests with incremental Cloud SQL upserts and real `%` + ETA progress (and use the Cloud Run Job for full batch re-assessments)."*
4. *(Optional 15-second security flex)*: Sign out → sign in with your rotated Vendor B token to show **zero** NordicCloud data leaks across tenants.

## Minute 2:15 – 4:00 | Live HITL Review, Verbatim Citations & Grounded Agent (Tab 2: Admin Console)
1. Click **NordicCloud Sp. z o.o.** → show live **Gemma 3 4B** verdicts, separated **`Confirmed Gaps` vs. `Uncertainty`** deterministic risk scores, and exact verbatim `[nordiccloud_security_packet_2026.pdf, p. X]` citations.
2. Click **Approve** on met controls (or **Edit Verdict** with a mandatory reviewer note) → point to the **Immutable Audit Log** updating live in Cloud SQL.
3. Ask the **ADK Admin Agent** in the right-hand chat pane:
   > *"Summarize NordicCloud's GDPR compliance with exact page citations and draft a follow-up email for any gaps."*
   - Highlight: *"The agent connects with a `SELECT`-only DB role and can only return drafts — never send or mutate verdicts autonomously."*
4. Click **Finalize & Release Follow-Ups** → flip back to Tab 1 (Vendor A session) and refresh to show the newly approved follow-ups appearing **only after human approval**.

## Minute 4:00 – 5:00 | CI Regression Gate & Quantitative Proof (Tab 3: GitHub Actions / Terminal)
- Show the green **GitHub Actions** CI run (30 unit tests + offline deterministic pipeline gate + `terraform fmt`).
- Close with honest figures: fair chunking comparison **`Recall@3: 0.24 → 0.94`**, **`0` cross-tenant leaks**, **`--live` 21-case real-model eval harness**, and **`~\$0.04/assessment`** modeled production unit economics.

---

## Post-Demo Cleanup (Pause Cloud SQL to \$0/hr)
```bash
gcloud sql instances patch supplier-risk-pg-dev --activation-policy=NEVER --project=<YOUR_GCP_PROJECT_ID>
```
