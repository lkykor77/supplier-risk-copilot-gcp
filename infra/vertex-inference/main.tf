# Vertex AI Inference Infrastructure (Terraform)
# Covers BOTH:
#   1. Vertex AI Gemini (EU endpoint, pay-per-token, $0 idle -> Free Trial default)
#   2. Vertex AI Model Garden Dedicated Endpoint (Gemma 2 9B on L4 -> disabled on Free Trial)

variable "project_id" {
  type = string
}

variable "vertex_eu_region" {
  description = "EU fallback region for Vertex AI Gemini & Model Garden (europe-central2 has limited GPU/Gemini coverage)."
  type        = string
  default     = "europe-west4"
  validation {
    condition     = startswith(var.vertex_eu_region, "europe-")
    error_message = "EU residency constraint: vertex_eu_region must be a European region (europe-*)."
  }
}

variable "enable_model_garden_endpoint" {
  description = "Set true ONLY on a paid billing account with L4 GPU quota. Keep false on GCP Free Trial."
  type        = bool
  default     = false
}

# Enable Vertex AI API (required for both Gemini and Model Garden)
resource "google_project_service" "aiplatform" {
  project            = var.project_id
  service            = "aiplatform.googleapis.com"
  disable_on_destroy = false
}

# --- 1. Vertex AI Gemini (EU) ---
# Zero dedicated infrastructure to provision! Access is governed strictly by least-privilege IAM
# (roles/aiplatform.user granted to sa-assessment-worker and sa-admin-agent in infra/core).

# --- 2. Vertex AI Model Garden Dedicated Endpoint (Optional Enterprise Tier) ---
resource "google_vertex_ai_endpoint" "gemma_endpoint" {
  count        = var.enable_model_garden_endpoint ? 1 : 0
  name         = "supplier-risk-gemma-9b"
  display_name = "Supplier Risk Gemma 2 9B (EU)"
  location     = var.vertex_eu_region
  project      = var.project_id

  depends_on = [google_project_service.aiplatform]
}

output "vertex_gemini_region" {
  value = var.vertex_eu_region
}

output "model_garden_endpoint_id" {
  value = var.enable_model_garden_endpoint ? google_vertex_ai_endpoint.gemma_endpoint[0].id : null
}
