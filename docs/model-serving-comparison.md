# Model Serving Comparison: GKE (`vLLM`) vs. Vertex AI Model Garden vs. Vertex AI Gemini

> **Builds on:** [docs/architecture-options.md](./architecture-options.md), [ADR-0003](../adr/0003-hybrid-model-serving-vertex-and-gke.md)  
> **Deployments:** [infra/gke-inference/](../infra/gke-inference/), [infra/vertex-inference/](../infra/vertex-inference/)  
> **Unified Router Code:** [services/model_router/](../services/model_router/)

---

## 1. Workload Baseline for Cost & Throughput Math

To compare apples-to-apples, define **1,000 supplier pages** (~15–20 vendor packets) assessed against **25 controls** (ISO 27001 + NIST CSF + GDPR):
- Average retrieved context + system/control prompt per control call: ~3,000 input tokens × 25 controls × 20 packets ≈ **1.5M input tokens**.
- Structured JSON output (verdict, rationale, citations, follow-up questions): ~300 output tokens × 500 control calls ≈ **150k output tokens**.

---

## 2. Side-by-Side Comparison Matrix

| Dimension | Vertex AI Gemini (`gemini-2.5-flash`, EU) | Vertex AI Model Garden (`gemma-2-9b-it` on L4, EU) | Self-Hosted GKE (`vLLM` + `gemma-2-9b-it` on L4, Warsaw) | Free-Trial GKE CPU (`ollama` + `gemma2:2b` on `e2-standard-4`, Warsaw) |
| :--- | :--- | :--- | :--- | :--- |
| **Cost per 1k Pages (Active Compute)** | **~\$0.35 – \$0.60** (1.5M in @ ~\$0.15/1M + 150k out @ ~\$0.60/1M) | **~\$0.20** if fully saturated (~15 min of `g2-standard-4` L4 @ ~\$0.85/hr) | **~\$0.08 – \$0.20** if batch-packed on Spot L4 (~\$0.28/hr) | **~\$0.15 – \$0.25** on Spot `e2-standard-4` (~\$0.05/hr, ~3–4 hrs total CPU) |
| **Monthly Cost at 200 Vendors/yr (~20k pages/yr, Spiky Idle)** | **< \$1/month** (\$0 when idle!) | **~\$620/month** (dedicated L4 endpoint billed 24/7 unless manually undeployed) | **~\$200/mo** always-on Spot, or **~\$5–\$15/mo** if node pool scales `0 -> 1` for batch runs | **~\$2–\$5/month** (zonal GKE \$0 control plane + scale-to-0 Spot CPU) |
| **Fits Un-Upgraded GCP Free Trial?** | **Yes** (pay-per-token, `0` GPU) | **No** (`0` GPU quota on Free Trial) | **No** (`0` GPU quota; parameterized `enable_gpu_node_pool = false`) | **Yes** (`0` GPU, 4 vCPUs ≤ 8 vCPU cap) |
| **Cold-Start Latency** | **< 1s** (always warm serverless API) | **~0s** once deployed (initial deploy takes **10–15 min**) | **3–5 min** from `0 -> 1` nodes (VM boot + GPU driver + 18 GB weight load); **< 1s** when warm | **2–3 min** from `0 -> 1` nodes (VM boot + 1.6 GB Q4 weight load); **< 1s** when warm |
| **Throughput** | **Very High** (managed quota, parallel async calls; **1k pages in ~2–4 min**) | **~40–60 tok/s** per L4 (continuous batching; **1k pages in ~15–20 min**) | **~50–80 tok/s** per L4 with `vLLM` PagedAttention (**1k pages in ~12–18 min**) | **~8–15 tok/s** on 4 vCPUs (**demo-only**, single packet ~2–4 min) |
| **Data-Privacy & Residency Posture** | **Strong EU:** `europe-west4` endpoint, TLS 1.3, Enterprise AI zero-data-retention / no training | **Strong EU:** Dedicated VM in `europe-west4`, weights & memory isolated to your project | **Maximum (Warsaw-only):** Zero bytes leave `europe-central2`; private VPC, default-deny `NetworkPolicy` | **Maximum (Warsaw-only):** Identical K8s isolation & `europe-central2` residency |
| **Operational Effort** | **Minimal** (IAM role + SDK call; zero patching/scaling ops) | **Low–Medium** (Endpoint lifecycle, manual undeploy/redeploy to avoid idle burn, GPU quota) | **High** (GKE upgrades, NVIDIA driver DaemonSet, `vLLM` tuning, HPA, weight caching, ILB) | **Medium** (Same K8s/Terraform ops minus GPU drivers) |

---

## 3. Config-Driven Model Switching (`services/model_router/`)

All four backends sit behind a single `ModelProvider` interface and `ModelRouter` (which enforces EU residency, structured JSON parsing, and automatic schema-repair retries):

```bash
# Default (fast, accurate, $0 idle on Free Trial):
MODEL_BACKEND=vertex_gemini MODEL_NAME=gemini-2.5-flash VERTEX_EU_REGION=europe-west4

# Live Free-Trial GKE open-weight showcase (Warsaw, 0 GPUs):
MODEL_BACKEND=gke_cpu_ollama MODEL_NAME=gemma2:2b GKE_MODEL_ENDPOINT_URL=http://10.128.0.15:11434

# Production GKE vLLM L4 GPU (flip enable_gpu_node_pool=true on paid account):
MODEL_BACKEND=gke_vllm MODEL_NAME=google/gemma-2-9b-it GKE_MODEL_ENDPOINT_URL=http://10.128.0.20:8000

# Vertex AI Model Garden dedicated endpoint:
MODEL_BACKEND=vertex_model_garden VERTEX_MODEL_GARDEN_ENDPOINT_ID=projects/.../endpoints/...
```

---

## 4. Recommendation for the Demo (and How to Defend It in an FDE Interview)

**Recommendation:** Use **Vertex AI Gemini (`gemini-2.5-flash`, `europe-west4`) as the default engine**, paired with the **scale-to-zero Warsaw GKE open-weight backend (`gemma2:2b` CPU for Free Trial; `vLLM` + L4 GPU parameterized in Terraform)** as a live-toggleable option in the Admin UI / config.

**Why this wins the FDE interview:**
1. **Unit Economics Match Workload Shape:** At 200 vendors/year (~1–2 assessments/day), an always-on L4 GPU (\$620/mo) is **>500× more expensive** than pay-per-token Gemini Flash (< \$1/mo). Dedicated GPUs only beat serverless pay-per-token at sustained high volume (~500k–1M+ pages/month) or when a customer has a hard regulatory mandate prohibiting managed AI APIs.
2. **Respects Real GCP Quotas:** Calling out Free Trial `0` GPU / ≤ 8 vCPU limits—and solving it with a single zonal GKE cluster (\$0 control plane) + scale-to-zero CPU pool + parameterized `enable_gpu_node_pool = false`—demonstrates authentic Google Cloud FinOps and quota literacy.
3. **Zero Lock-In & Sovereignty Escape Hatch:** Because `ModelRouter` abstracts the backend behind config, a regulated European bank that refuses `europe-west4` Vertex AI can flip `MODEL_BACKEND=gke_vllm` and `enable_gpu_node_pool=true` to run 100% inside `europe-central2` with zero assessment-pipeline code changes.
