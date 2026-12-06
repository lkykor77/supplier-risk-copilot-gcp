# GKE Inference Cluster & Node Pools (Terraform)
# Primary region/zone: europe-central2-a (single zonal cluster = $0 control-plane fee)
# Free Trial Safe: enable_gpu_node_pool defaults to false (0 GPUs, <= 4 vCPUs active).

variable "project_id" {
  type = string
}

variable "zone" {
  type    = string
  default = "europe-central2-a"
}

variable "network" {
  type    = string
  default = "default"
}

variable "subnetwork" {
  type    = string
  default = "default"
}

variable "enable_gpu_node_pool" {
  description = "Set true ONLY on a paid billing account with L4 GPU quota. Keep false on GCP Free Trial (0 GPUs)."
  type        = bool
  default     = false
}

resource "google_service_account" "gke_inference" {
  account_id   = "sa-gke-inference"
  display_name = "GKE Open-Weight Inference Workload Identity SA"
}

resource "google_container_cluster" "inference" {
  name     = "supplier-risk-inference"
  location = var.zone # Single zonal cluster -> $0 GKE management fee

  remove_default_node_pool = true
  initial_node_count       = 1

  network    = var.network
  subnetwork = var.subnetwork

  # Workload Identity enabled for least-privilege pod IAM
  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  # Private nodes (no public IPs on inference worker nodes)
  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = false
    master_ipv4_cidr_block  = "172.16.0.0/28"
  }

  network_policy {
    enabled = true
  }
}

# 1. Free-Trial-Compatible CPU Pool (1x e2-standard-4 = 4 vCPU, under 8 vCPU Free Trial limit)
resource "google_container_node_pool" "cpu_inference" {
  name       = "cpu-inference-pool"
  location   = var.zone
  cluster    = google_container_cluster.inference.name
  node_count = 0 # Scale to 0 when idle ($0 compute cost)

  autoscaling {
    min_node_count = 0
    max_node_count = 1
  }

  node_config {
    machine_type    = "e2-standard-4"
    disk_size_gb    = 50
    spot            = true
    service_account = google_service_account.gke_inference.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]

    labels = {
      workload = "open-weight-cpu"
    }
    taint {
      key    = "workload"
      value  = "inference"
      effect = "NO_SCHEDULE"
    }
  }
}

# 2. Production L4 GPU Pool for vLLM (Gemma 2 9B) — disabled on Free Trial
resource "google_container_node_pool" "l4_gpu_inference" {
  count      = var.enable_gpu_node_pool ? 1 : 0
  name       = "l4-gpu-vllm-pool"
  location   = var.zone
  cluster    = google_container_cluster.inference.name
  node_count = 0

  autoscaling {
    min_node_count = 0
    max_node_count = 2
  }

  node_config {
    machine_type = "g2-standard-4" # 4 vCPU, 16 GB RAM, 1x NVIDIA L4 (24 GB VRAM)
    disk_size_gb = 100
    spot         = true

    guest_accelerator {
      type  = "nvidia-l4"
      count = 1
      gpu_driver_installation_config {
        gpu_driver_version = "DEFAULT"
      }
    }

    service_account = google_service_account.gke_inference.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]

    labels = {
      workload = "vllm-gpu"
    }
    taint {
      key    = "nvidia.com/gpu"
      value  = "present"
      effect = "NO_SCHEDULE"
    }
  }
}
