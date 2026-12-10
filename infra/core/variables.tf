variable "project_id" {
  type = string
}

variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be 'dev' or 'prod'."
  }
}

variable "region" {
  description = "Primary residency region (Warsaw)."
  type        = string
  default     = "europe-central2"
  validation {
    condition     = startswith(var.region, "europe-")
    error_message = "Primary region must be in Europe (europe-*)."
  }
}

variable "vertex_eu_region" {
  description = "EU fallback region for Vertex AI / SDP."
  type        = string
  default     = "europe-west4"
  validation {
    condition     = startswith(var.vertex_eu_region, "europe-")
    error_message = "Vertex AI region must be in Europe (europe-*)."
  }
}

variable "db_tier" {
  description = "Cloud SQL tier (db-f1-micro for Free Trial dev; db-custom-2-8192 for prod)."
  type        = string
  default     = "db-f1-micro"
}

variable "enable_db_ha" {
  type    = bool
  default = false
}

variable "image_tag" {
  type    = string
  default = "latest"
}

variable "model_backend" {
  type    = string
  default = "vertex_gemini"
}

variable "ai_assessment_kill_switch" {
  description = "When true, bypasses LLM assessment and routes packets straight to human-only review."
  type        = bool
  default     = false
}

variable "canary_traffic_percent" {
  description = "Percentage of traffic routed to the candidate canary revision (0..100)."
  type        = number
  default     = 0
}

variable "alert_notification_channels" {
  type    = list(string)
  default = []
}

variable "db_password" {
  description = "Cloud SQL postgres password (pass via tfvars or Secret Manager, never commit)."
  type        = string
  sensitive   = true
  default     = ""
}

variable "enable_iap_lb" {
  description = "Provision Serverless NEG + Backend Service with Identity-Aware Proxy (IAP) for admin-console (set false on Free Trial dev)."
  type        = bool
  default     = false
}

variable "iap_oauth_client_id" {
  type    = string
  default = ""
}

variable "iap_oauth_client_secret" {
  type      = string
  sensitive = true
  default   = ""
}
