# Assessment Pipeline — Verdicts, Citation Grounding, Risk Scoring & HITL Review

> **Builds on:** [docs/ingestion-rag-pipeline.md](./ingestion-rag-pipeline.md), [docs/model-serving-comparison.md](./model-serving-comparison.md), [ADR-0003](../adr/0003-hybrid-model-serving-vertex-and-gke.md)  
> **Service Location:** [services/assessment_worker/](../services/assessment_worker/)  
> **Prompt Templates:** [prompts/assessment_system.txt](../prompts/assessment_system.txt), [prompts/assessment_control_user.txt](../prompts/assessment_control_user.txt)

---

## 1. End-to-End Assessment & HITL State Machine

```mermaid
flowchart LR
  CTL["Control Catalog\n(ISO 27001 / NIST CSF / GDPR)"] --> RET["Tenant-Scoped RAG\n(pgvector + RLS)"]
  RET -->|"0 chunks / low sim"| IE["Short-Circuit:\ninsufficient_evidence\n(no LLM guessing)"]
  RET -->|"Top-k chunks"| LLM["ModelRouter\n(Vertex Gemini EU\nor GKE Open-Weight)"]
  LLM --> VAL["Schema + Verbatim\nCitation Validator"]
  VAL -->|"Invalid JSON or\nforged/missing citation"| LLM
  VAL -->|"Valid"| SCR["Deterministic\nRisk Scorer"]
  SCR --> PR["Persist Finding\nstatus=PENDING_REVIEW"]
  PR --> REV["Human Reviewer\n(approve / edit / reject\n+ immutable audit log)"]
  REV -->|"All findings resolved"| FIN["FINALIZED\nRelease approved\nfollow-ups to vendor"]
```

---

## 2. FDE Design Decisions & Challenged Assumptions

1. **Deterministic Risk Scoring vs. LLM-Generated Scores (Challenged Assumption):**
   - *Trap:* Asking an LLM to invent a `0–100` risk score leads to nondeterministic drift across runs and models (Gemini vs. Gemma).
   - *Decision:* The LLM returns structured `verdict`, `rationale`, `citations`, `confidence`, and `suggested_follow_ups`, while **authoritative risk scoring is computed deterministically in code** from `(verdict, control_weight)`:
     - `met` → **0% penalty**
     - `partially_met` → **50% penalty**
     - `insufficient_evidence` → **85% penalty** (explicitly tracked separately as *uncertainty risk* vs. *confirmed gap risk* so reviewers know whether a vendor is risky or simply missing documentation!)
     - `not_met` → **100% penalty**
2. **Strict Citation Grounding (Zero Hallucinations):**
   - Any verdict in `{met, partially_met, not_met}` **must** cite ≥ 1 verbatim quote whose `(document, page)` matches a retrieved chunk for that tenant and whose `quote` appears verbatim (whitespace-normalized) in that chunk's text.
   - Missing, wrong-page, or fabricated quotes are **rejected** and fed back into an automatic **repair retry** (up to 2 retries). If the model still fails to ground the finding, the pipeline fails closed rather than persisting an ungrounded verdict.
3. **`insufficient_evidence` Instead of Guessing:**
   - When retrieval returns no chunks above the similarity floor, the pipeline **never calls the LLM**—it deterministically emits `insufficient_evidence` with a targeted follow-up question.
   - When chunks are retrieved but do not directly answer the control, the prompt and validator enforce `insufficient_evidence` with `citations: []`.
4. **Human-in-the-Loop Gate Before Finalization or Vendor Follow-Ups:**
   - AI findings start in `PENDING_REVIEW`; follow-up questions start with `approved_for_vendor = FALSE`.
   - Reviewers must explicitly `approve`, `edit` (with mandatory `reviewer_note`), or `reject` findings. Every action writes an immutable `review_audit_log` entry (`actor_id`, `action`, `before`, `after`, `reason`, `timestamp`).
   - Finalizing an assessment is **blocked** while any finding remains `PENDING_REVIEW` or unresolved `REJECTED`. Only on `FINALIZED` are approved follow-up questions released to the Vendor Portal.
