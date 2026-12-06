#!/usr/bin/env bash
# Reference deployment script for Vertex AI Model Garden (Gemma 2 9B on L4 GPU, EU)
# NOTE: Requires a paid billing account with NVIDIA_L4_GPUS quota in europe-west4.
# Do NOT run on an un-upgraded GCP Free Trial account (0 GPU quota).

set -euo pipefail

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT}"
REGION="${VERTEX_EU_REGION:-europe-west4}"
MODEL_ID="publishers/google/models/gemma2@gemma-2-9b-it"

echo "Deploying ${MODEL_ID} to Vertex AI Model Garden in ${REGION}..."

gcloud ai model-garden models deploy \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --model="${MODEL_ID}" \
  --machine-type="g2-standard-4" \
  --accelerator-type="NVIDIA_L4" \
  --accelerator-count=1 \
  --endpoint-display-name="supplier-risk-gemma-9b" \
  --accept-eula

echo "Deployment initiated. Remember to undeploy the endpoint when idle to avoid ~$0.80/hr GPU charges."
