# Google Cloud FDE Interview Defense Guide

> Top 10 tough follow-up questions a Google Cloud Forward Deployed Engineer interviewer will ask about this architecture—with crisp 30-second answers backed by our ADRs and code.

---

### 1. Why Cloud SQL `pgvector` instead of Vertex AI Vector Search or AlloyDB?
- **30s Answer:** At 200 vendors (~100k chunks), `pgvector` HNSW in Cloud SQL gives sub-10ms retrieval, **transactional consistency** with operational HITL state, **single-transaction GDPR Right-to-Erasure**, and **PostgreSQL `FORCE ROW LEVEL SECURITY`** for ~\$10/mo—vs. ~\$70+/mo for an always-on Vector Search endpoint or ~\$200+/mo for AlloyDB. At >5,000 vendors / >10M chunks, we migrate wire-compatibly to **AlloyDB with ScaNN** with zero app rewrites ([ADR-0002](../adr/0002-cloud-sql-pgvector-with-rls.md)).

### 2. Why not deploy Gemma on Vertex AI Model Garden instead of GKE?
- **30s Answer:** Dedicated Model Garden endpoints require L4 GPU quota (`0` on Free Trial) and bill ~\$620/mo 24/7 unless manually undeployed. For a spiky 200-vendor workload, **Vertex AI Gemini Flash EU** costs **< \$1/mo** (\$0 idle). Meanwhile, our optional **zonal GKE** module (`enable_gpu_node_pool = false` on Free Trial, `vLLM` L4 in prod) gives us a true **Warsaw-only (`europe-central2`) sovereignty escape hatch** with NetworkPolicies and scale-to-zero node pools ([ADR-0003](../adr/0003-hybrid-model-serving-vertex-and-gke.md)).

### 3. What if a Polish bank refuses `europe-west4` Vertex AI and mandates 100% `europe-central2`?
- **30s Answer:** Zero pipeline rewrite: flip `MODEL_BACKEND=gke_vllm` + `enable_gpu_node_pool=true` in `europe-central2-a` for inference, and swap the `OcrBackend` adapter from Document AI `eu` to self-hosted Docling/PaddleOCR pods on GKE. Tradeoff: higher GPU/ops cost (~$600+/mo) and slightly noisier table OCR vs. Document AI—which is why we present it as an explicit customer tier.

### 4. How do you stop indirect prompt injection hidden inside a vendor's PDF?
- **30s Answer:** Defense-in-depth across 4 layers—never trusting the prompt alone: (1) `<supplier_evidence>` untrusted-data framing, (2) **verbatim citation validation** in Python that rejects any verdict lacking an exact substring quote from the cited page, (3) **`adk_readonly_role` (`SELECT`-only)** so the ADK agent physically cannot mutate DB records, and (4) mandatory **human approval** before verdicts finalize or follow-ups are released, plus **Model Armor** in enterprise prod ([security-and-privacy-review.md](./security-and-privacy-review.md)).

### 5. Why compute risk scores in Python instead of letting the LLM output them?
- **30s Answer:** LLMs are nondeterministic at arithmetic and drift across model versions. Computing weighted scores deterministically from `(verdict, control_weight)` guarantees auditability and lets us separate **`confirmed_gap_score`** from **`uncertainty_score`** (`insufficient_evidence`), so reviewers immediately see whether a supplier is genuinely non-compliant or just missing a document ([assessment-pipeline.md](./assessment-pipeline.md)).

### 6. Why did you add a selective allowlist in Sensitive Data Protection (SDP)?
- **30s Answer:** Blindly redacting all `EMAIL_ADDRESS` entities breaks compliance controls like `BUYER-01` (*"identifies a security contact"*, `security@`) and GDPR Art. 37 (`dpo@`). Our SDP policy redacts API keys, IBANs, phone numbers, and personal employee emails while preserving functional security/privacy contacts—and logs only redaction *counts*, never the redacted values ([sdp.py](../services/ingestion_worker/sdp.py)).

### 7. How do you handle re-indexing when you change chunk sizes or embedding models?
- **30s Answer:** Blue/green **`index_version`** keys in `document_chunks` and `index_versions`. We backfill `v2` chunks alongside live `v1` chunks via `reindex_documents()`, validate Recall@k offline, atomically flip `is_active = TRUE` on `v2`, and garbage-collect `v1` after a rollback window—zero downtime ([ingestion-rag-pipeline.md](./ingestion-rag-pipeline.md)).

### 8. How does GDPR Art. 17 Right-to-Erasure work across the whole stack?
- **30s Answer:** Because vendors, submissions, documents, chunks+vectors, assessments, and ADK sessions all live in Cloud SQL with `ON DELETE CASCADE` on `tenant_id`, Admin offboarding deletes the GCS prefix `tenants/{tenant_id}/` and cascades the DB delete in one transaction—leaving zero orphaned vectors—while Vertex AI/Document AI retain **0 seconds** of prompt data and Cloud Logging never logs raw PDF text.

### 9. How do you prevent LLM-as-judge circularity in evaluation?
- **30s Answer:** We run deterministic offline CI gates (50 labeled retrieval pairs, verbatim citation checks, 20 scripted agent scenarios) on every PR, pair online **Vertex AI Gen AI Evaluation Service** (`GROUNDEDNESS`, `COHERENCE`) with a **20% human reviewer spot-check**, and track judge-vs-human Cohen's κ agreement before promoting prompt/model canaries ([evaluation-and-observability.md](./evaluation-and-observability.md)).

### 10. What happens if Vertex AI goes down or starts hallucinating in production?
- **30s Answer:** Two 10-second mitigations: (1) roll back a bad prompt/model canary revision (`gcloud run services update-traffic`), or (2) flip `AI_ASSESSMENT_KILL_SWITCH=true`, which bypasses LLM calls and routes parsed packets straight to `PENDING_REVIEW` human-only review so vendor onboarding never stops ([delivery-and-runbook.md](./delivery-and-runbook.md)).
