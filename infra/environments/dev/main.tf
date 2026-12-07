# DEV Environment — Strictly GCP Free Trial Safe ($300 / 90d, 0 GPUs, <= 8 vCPUs/region)
terraform {
  required_version = ">= 1.7.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
  # Uncomment for remote GCS state in your dev project:
  # backend "gcs" {
  #   bucket = "supplier-risk-tfstate-dev"
  #   prefix = "dev"
  # }
}

provider "google" {
  project = var.dev_project_id
  region  = "europe-central2"
}

variable "dev_project_id" {
  type = string
}

variable "image_tag" {
  type    = string
  default = "latest"
}

variable "ai_assessment_kill_switch" {
  type    = bool
  default = false
}

variable "db_password" {
  type      = string
  sensitive = true
  default   = ""
}

module "core" {
  source                    = "../../core"
  project_id                = var.dev_project_id
  environment               = "dev"
  region                    = "europe-central2"
  vertex_eu_region          = "europe-west4"
  db_tier                   = "db-f1-micro" # Free-Trial-friendly micro instance
  enable_db_ha              = false
  image_tag                 = var.image_tag
  model_backend             = "vertex_gemini"
  ai_assessment_kill_switch = var.ai_assessment_kill_switch
  db_password               = var.db_password
}

module "vertex_inference" {
  source                       = "../../vertex-inference"
  project_id                   = var.dev_project_id
  vertex_eu_region             = "europe-west4"
  enable_model_garden_endpoint = false # Free Trial = 0 GPU quota
}

output "vendor_portal_url" {
  value = module.core.vendor_portal_url
}

output "admin_console_url" {
  value = module.core.admin_console_url
}

# Optional: uncomment during live interview demo to showcase Warsaw GKE CPU serving (scale-to-0)
# module "gke_inference" {
#   source               = "../../gke-inference"
#   project_id           = var.dev_project_id
#   zone                 = "europe-central2-a"
#   enable_gpu_node_pool = false # Keep false on Free Trial!
# }
