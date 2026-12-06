# PROD Environment — Separate GCP Project (Enterprise HA, Regional Cloud SQL, Optional GPU Pool)
terraform {
  required_version = ">= 1.7.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
  # Remote GCS state bucket strictly isolated in the prod GCP project:
  # backend "gcs" {
  #   bucket = "supplier-risk-tfstate-prod"
  #   prefix = "prod"
  # }
}

provider "google" {
  project = var.prod_project_id
  region  = "europe-central2"
}

variable "prod_project_id" {
  type = string
}

variable "image_tag" {
  type = string
}

variable "ai_assessment_kill_switch" {
  type    = bool
  default = false
}

variable "enable_gpu_node_pool" {
  type    = bool
  default = false
}

module "core" {
  source                    = "../../core"
  project_id                = var.prod_project_id
  environment               = "prod"
  region                    = "europe-central2"
  vertex_eu_region          = "europe-west4"
  db_tier                   = "db-custom-2-8192"
  enable_db_ha              = true
  image_tag                 = var.image_tag
  model_backend             = "vertex_gemini"
  ai_assessment_kill_switch = var.ai_assessment_kill_switch
}

module "vertex_inference" {
  source                       = "../../vertex-inference"
  project_id                   = var.prod_project_id
  vertex_eu_region             = "europe-west4"
  enable_model_garden_endpoint = false
}

module "gke_inference" {
  source               = "../../gke-inference"
  project_id           = var.prod_project_id
  zone                 = "europe-central2-a"
  enable_gpu_node_pool = var.enable_gpu_node_pool
}
