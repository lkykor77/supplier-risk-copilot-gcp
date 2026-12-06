---
trigger: always_on
description: Project context, architecture goal, constraints, and FDE interview working style for Supplier Risk AI Copilot on Google Cloud.
---

# Project Context: Supplier Risk AI Copilot on Google Cloud

## Current Baseline
- **Original repo:** `github.com/lkykor77/Supplier_Risk_AI_Copilot` (duplicated here as `github.com/lkykor77/supplier-risk-copilot-gcp`).
- **Today it runs locally:** Python + JavaScript, PDF/OCR ingestion (JSON, text PDFs, scanned PDFs), an open-weight LLM via LM Studio, local RAG with page-level citations, structured-output validation, risk scoring against ISO 27001 / NIST CSF, human-in-the-loop review, 64 tests.
- **Why it is local-only today:** Supplier documents are confidential (security policies, infrastructure details, incident procedures).

## Redesign Goal
Redesign the application as a multi-component, production-grade system on **Google Cloud** that can be demoed and defended in a **Google Cloud Forward Deployed Engineer (FDE)** interview.

## Target Components
1. **Vendor portal:** Suppliers sign in and upload security documentation and questionnaires.
2. **Ingestion pipeline:** OCR/parsing, chunking, embeddings, and indexing into a RAG store while preserving document/page/section provenance.
3. **Model serving:** An open-weight model on GKE, and/or Gemini or open models on Vertex AI.
4. **Assessment pipeline:** Generates a verdict per control, a risk score, and follow-up questions for the vendor — each finding citing source document + page — with human review/approval before anything is final.
5. **Admin interface:** Reviewers browse vendors, findings, and evidence, and chat with an agent (built with Agent Development Kit / ADK) that can look up vendor information.
6. **Evaluation, observability, security, and CI/CD** around all of the above.

## Hard Constraints
- **Confidential third-party data:** Treat all supplier documents and derived artifacts as sensitive.
- **EU data residency:** Prefer `europe-central2` (Warsaw). Flag any service/model availability gaps in `europe-central2` and explicitly discuss EU fallback regions and tradeoffs.
- **Least-privilege access:** Scoped IAM roles, service accounts per component, Workload Identity, no broad defaults.
- **Strict tenant isolation:** Vendors must never see other vendors' data (enforced across storage, indexing/retrieval, auth, and API layers).
- **Reproducible infrastructure:** Managed with Terraform (`infra/`).
- **Portfolio-friendly cost & strict GCP Free Trial limits:** Stay strictly within an un-upgraded **GCP Free Trial** account (\$300 / 90-day credits, **`0` GPUs**, **≤ 8 vCPUs/region**, no paid billing upgrade). Scale-to-zero or tear-down-friendly everywhere; for GKE open-weight model serving, run a small quantized CPU model (e.g., 2B–3B on 1x `e2-standard-4` scale-to-zero zonal cluster with \$0 control-plane fee) and parameterize production L4/A100 GPU node pools behind a disabled Terraform flag (`enable_gpu_node_pool = false`).

## Working Style & Output Conventions
- **Incremental outputs:** Each prompt builds on what previous prompts produced. Persist outputs cleanly in the repo under `docs/`, `adr/`, `infra/`, etc.
- **Challenge assumptions & explain tradeoffs:** Do not just produce code or designs uncritically. Explicitly challenge assumptions, surface edge cases (e.g., `europe-central2` model/GPU availability, tenant isolation pitfalls, cost vs. latency vs. privacy tradeoffs), and document the reasoning behind each decision—in an FDE interview, the *why* matters more than the code itself.
