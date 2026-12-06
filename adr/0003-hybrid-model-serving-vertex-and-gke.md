# ADR-0003: Pluggable Hybrid Model Serving (Vertex AI Gemini Default + GKE Open-Weight Toggle)

- **Status:** Accepted
- **Date:** 2026-12-06
- **Context:** [docs/scoping.md](../docs/scoping.md), [docs/architecture-options.md](../docs/architecture-options.md)

## Context & Problem Statement
The assessment pipeline needs reliable structured JSON output (per-control verdict, rationale, follow-up questions, and verbatim `{doc, page}` citations) for confidential supplier documents under EU data residency. We also want to demonstrate **both** managed Vertex AI and Kubernetes-hosted open-weight model serving in an FDE interview while staying strictly within **un-upgraded GCP Free Trial limits** (`0` GPUs, ≤ 8 vCPUs/region, \$300 credits).

## Decision
Implement a **Model Router abstraction** (`LLMProvider` interface with strict Pydantic/JSON-schema validation + citation verifier) supporting two selectable backends per assessment run:

1. **Default Backend — Vertex AI Gemini (`gemini-2.5-flash` via EU endpoint, e.g., `europe-west4` / `europe-west1`):**
   - Pay-per-token (\$0 idle), native constrained JSON schema decoding, low latency (~1–3s/control), high instruction-following accuracy on complex ISO 27001 / NIST CSF / GDPR controls, covered by Google Cloud Enterprise AI zero-data-retention / no-training terms.
2. **Open-Weight Showcase Backend — Self-Hosted on GKE (`europe-central2-a`):**
   - Runs in an isolated zonal GKE cluster (**\$0 cluster management fee**) with Workload Identity, K8s `NetworkPolicy` (default-deny egress), and an internal ClusterIP / Private Ingress endpoint.
   - **Free Trial Mode (`enable_gpu_node_pool = false`, default):** Scale-to-zero `e2-standard-4` (4 vCPUs, 16 GB RAM — under the 8 vCPU Free Trial limit) running **Ollama / `llama.cpp` OpenAI-compatible server** with a quantized 2B–3B open-weight model (`gemma2:2b` or `qwen2.5:3b`). Proves 100% Warsaw-only inference and K8s serving architecture live at near-\$0 cost.
   - **Enterprise Production Mode (`enable_gpu_node_pool = true`):** Parameterized Terraform node pool for **`g2-standard-4` (1x NVIDIA L4 GPU)** serving **Llama 3.1 8B / Gemma 2 9B / Qwen 2.5 14B via `vLLM`** with continuous batching, GPU utilization HPA, and Spot/on-demand fallback.

## Alternatives Considered
- **Vertex AI Model Garden (Self-Deployed Open-Weight Endpoints):** Requires dedicated GPU quotas (`0` on Free Trial) and incurs always-on VM/GPU hourly billing (~\$600+/mo for L4) even with zero traffic. Also hides Kubernetes networking/security mechanics that are valuable to showcase in an FDE interview.
- **Vertex AI Gemini Only (No GKE):** Cheapest and simplest for a 200-vendor workload, *but* fails to answer enterprise customers who mandate strict single-region (`europe-central2`) open-weight sovereignty and omits GKE skills from the portfolio.
- **GKE Open-Weight Only (No Vertex AI):** On Free Trial CPU nodes, a 2B–3B model has noticeably lower structured-reasoning quality and higher latency (~15–30s/control) than Gemini Flash, hurting the live demo experience for full 25-control assessments.

## Consequences & Tradeoffs
- **Positive:** Best of both worlds—fast, high-accuracy, \$0-idle default assessments via Vertex AI Gemini EU, plus a live, toggleable Warsaw-only GKE open-weight backend that respects Free Trial `0` GPU / ≤ 8 vCPU quotas; demonstrates real FDE FinOps and hybrid-cloud judgment.
- **Negative / Risks:** Maintaining two provider adapters and prompt templates; small 2B–3B CPU models are more prone to JSON schema drift or weak citations than Gemini Flash.
- **Mitigation:** Enforce identical Pydantic schema validation + deterministic citation-existence verification across *both* backends, with up to 2 automatic schema-repair retries and explicit `model_id` + `provider` + `prompt_version` logging on every finding for apples-to-apples evaluation in `rag_eval.py`.
