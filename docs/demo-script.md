# 5-Minute Live Interview Demo Script

> **Goal:** Walk a Google Cloud FDE interviewer through the working system, security boundaries, hybrid Vertex/GKE FinOps judgment, and CI regression gates in 5 crisp minutes.

---

## Minute 0:00 – 0:45 | Architecture & The "Why" (Open [docs/architecture.md](./architecture.md))
- **Say:** *"This started as a local LM Studio prototype because supplier security policies are confidential. Moving it to Google Cloud meant preserving that confidentiality while adding multi-tenant isolation, EU residency (`europe-central2` primary), and real unit economics."*
- **Point to 3 things on the diagram:**
  1. **4-layer tenant isolation** (JWT `tenant_id` → API `404` → GCS V4 Signed URL prefix → PostgreSQL `FORCE ROW LEVEL SECURITY`).
  2. **Hybrid OCR & Model Router** (digital PDFs parsed free in Warsaw; scanned pages → Document AI `eu`; default Vertex Gemini Flash EU at ~\$0.04/assessment + toggleable Warsaw GKE open-weight backend).
  3. **Zero autonomous writes** (`adk_readonly_role` `SELECT`-only DB + HITL approval gate).

## Minute 0:45 – 1:45 | Vendor Portal & Security Controls (Show `services/vendor_portal/`)
- **Show:** `schema.sql` RLS policy on `follow_ups` (`approved_for_vendor = TRUE` enforced at the DB layer) and `malware.py` (EICAR + active PDF `/JavaScript` quarantine hook).
- **Highlight:** *"Even if a developer forgets a `WHERE` clause or a vendor guesses another submission UUID, Postgres RLS and server-minted Signed URLs make cross-tenant access impossible."*

## Minute 1:45 – 2:45 | Ingestion, SDP & Hybrid Model Serving (`services/ingestion_worker/` & `services/model_router/`)
- **Show:** `sdp.py` (redacts API keys/IBANs/personal emails while **preserving `security@` and `dpo@`** so ISO `BUYER-01` & GDPR Art. 37 remain verifiable!).
- **Show:** `infra/gke-inference/main.tf` (`enable_gpu_node_pool = false` for un-upgraded Free Trial `0` GPU safety, running quantized `gemma2:2b` on a scale-to-zero zonal cluster with \$0 control-plane fee, with one-flag L4 `vLLM` production upgrade).

## Minute 2:45 – 3:45 | Fail-Closed Assessment, HITL & ADK Admin Agent
- **Show:** `services/assessment_worker/validator.py` + `scoring.py` (*"Authoritative risk scores are deterministic in Python, never LLM arithmetic; forged or missing citations fail closed and trigger repair retries"*).
- **Show:** `services/admin_agent/tools.py` (`draft_followup_email` validates every `finding_id`, sets `sent: False` & `requires_human_confirmation: True`; scoped reviewer RBAC blocks unauthorized `doc_id` lookups).

## Minute 3:45 – 5:00 | Live Terminal Verification: CI Eval Gate & Kill Switch
Run in terminal:
```bash
python -m evals.benchmark_before_after
python -m unittest tests.test_vendor_portal tests.test_assessment_pipeline tests.test_admin_agent -v
```
- **Close with numbers:** *"Recall@3 jumped from 0.12 to 0.94 on 50 labeled pairs, cross-tenant leaks dropped from 161 to 0, 20/20 ADK agent scenarios pass with 100% RBAC and HITL gating, and if an LLM ever degrades in prod, `AI_ASSESSMENT_KILL_SWITCH=true` drops us cleanly into human-only review in 10 seconds."*
