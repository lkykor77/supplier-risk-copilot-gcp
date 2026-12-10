# Core Reusable Terraform Module — Supplier Risk AI Copilot (europe-central2)
# Enforces: EU residency, 8 dedicated least-privilege SAs, scale-to-zero Cloud Run,
# Cloud SQL Postgres 16 (pgvector + RLS), DLQ + Monitoring Alerts, and AI Kill Switch.

locals {
  apis = toset([
    "run.googleapis.com",
    "workflows.googleapis.com",
    "eventarc.googleapis.com",
    "pubsub.googleapis.com",
    "sqladmin.googleapis.com",
    "artifactregistry.googleapis.com",
    "aiplatform.googleapis.com",
    "documentai.googleapis.com",
    "dlp.googleapis.com",
    "secretmanager.googleapis.com",
    "monitoring.googleapis.com",
    "logging.googleapis.com",
  ])
  ar_prefix = "${var.region}-docker.pkg.dev/${var.project_id}/supplier-risk"
}

resource "google_project_service" "enabled" {
  for_each           = local.apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# ---------------------------------------------------------------------------
# 1. Artifact Registry (europe-central2) with Cleanup Policy (FinOps)
# ---------------------------------------------------------------------------
resource "google_artifact_registry_repository" "containers" {
  project       = var.project_id
  location      = var.region
  repository_id = "supplier-risk"
  format        = "DOCKER"

  cleanup_policies {
    id     = "keep-recent-10"
    action = "KEEP"
    most_recent_versions {
      keep_count = 10
    }
  }
  depends_on = [google_project_service.enabled]
}

# ---------------------------------------------------------------------------
# 2. Dedicated Least-Privilege Service Accounts (Zero Default Compute SA)
# ---------------------------------------------------------------------------
locals {
  service_accounts = {
    vendor_portal     = "sa-vendor-portal"
    admin_console     = "sa-admin-console"
    admin_agent       = "sa-admin-agent"
    ingestion_worker  = "sa-ingestion-worker"
    assessment_worker = "sa-assessment-worker"
    workflows_orch    = "sa-workflows-orch"
    eventarc_invoker  = "sa-eventarc-invoker"
    open_llm          = "sa-open-llm"
  }
}

resource "google_service_account" "components" {
  for_each     = local.service_accounts
  project      = var.project_id
  account_id   = each.value
  display_name = "Supplier Risk ${each.key} (${var.environment})"
}

# ---------------------------------------------------------------------------
# 3. Cloud Storage Raw Documents Bucket (europe-central2, Uniform Access, Versioned)
# ---------------------------------------------------------------------------
resource "google_storage_bucket" "raw_docs" {
  project                     = var.project_id
  name                        = "${var.project_id}-supplier-raw-docs-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 1095 # 3-year retention policy
    }
    action {
      type = "Delete"
    }
  }
}

# Least-privilege bucket IAM
resource "google_storage_bucket_iam_member" "vendor_portal_creator" {
  bucket = google_storage_bucket.raw_docs.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.components["vendor_portal"].email}"
}

resource "google_storage_bucket_iam_member" "ingestion_viewer" {
  bucket = google_storage_bucket.raw_docs.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.components["ingestion_worker"].email}"
}

resource "google_storage_bucket_iam_member" "admin_gdpr_purge" {
  bucket = google_storage_bucket.raw_docs.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.components["admin_console"].email}"
}

# Least-privilege project IAM for Cloud SQL & Vertex AI EU
resource "google_project_iam_member" "cloudsql_clients" {
  for_each = toset(["vendor_portal", "admin_console", "admin_agent", "ingestion_worker", "assessment_worker"])
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${google_service_account.components[each.value].email}"
}

resource "google_project_iam_member" "vertex_ai_users" {
  for_each = toset(["vendor_portal", "admin_console", "admin_agent", "ingestion_worker", "assessment_worker"])
  project  = var.project_id
  role     = "roles/aiplatform.user"
  member   = "serviceAccount:${google_service_account.components[each.value].email}"
}

# ---------------------------------------------------------------------------
# 4. Pub/Sub Dead-Letter Queue (DLQ)
# ---------------------------------------------------------------------------
resource "google_pubsub_topic" "ingestion_dlq" {
  project = var.project_id
  name    = "supplier-risk-ingestion-dlq"
  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
  depends_on = [google_project_service.enabled]
}

# ---------------------------------------------------------------------------
# 5. Cloud SQL PostgreSQL 16 (pgvector + RLS, europe-central2)
# ---------------------------------------------------------------------------
resource "google_sql_database_instance" "main" {
  project             = var.project_id
  name                = "supplier-risk-pg-${var.environment}"
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = var.environment == "prod"

  settings {
    edition           = "ENTERPRISE"
    tier              = var.db_tier
    availability_type = var.enable_db_ha ? "REGIONAL" : "ZONAL"
    disk_autoresize   = true
    disk_size         = 10

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = var.environment == "prod"
      location                       = "eu"
    }

    database_flags {
      name  = "cloudsql.enable_pgaudit"
      value = "on"
    }
  }
  depends_on = [google_project_service.enabled]
}

resource "google_sql_database" "copilot" {
  project  = var.project_id
  name     = "supplier_risk"
  instance = google_sql_database_instance.main.name
}

# ---------------------------------------------------------------------------
# 6. Cloud Run Services (Scale-to-Zero, Kill Switch & Canary-Ready)
# ---------------------------------------------------------------------------
# Warsaw Sovereign Open-Weight LLM (Ollama Gemma 3 4B, 4 vCPU / 8 GiB, scale-to-zero, IAM-only)
resource "google_cloud_run_v2_service" "open_llm" {
  project  = var.project_id
  name     = "open-llm"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.components["open_llm"].email
    timeout         = "300s"

    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }

    containers {
      image = "${local.ar_prefix}/open-llm:${var.image_tag}"
      env {
        name  = "OLLAMA_NUM_PARALLEL"
        value = "1"
      }
      ports {
        container_port = 8080
      }
      resources {
        limits = {
          cpu    = "4"
          memory = "12Gi"
        }
        cpu_idle = false
      }
    }
  }
  depends_on = [google_project_service.enabled]
}

# Only vendor-portal, admin-console, and admin-agent SAs can invoke open-llm (zero public access)
resource "google_cloud_run_v2_service_iam_member" "open_llm_invokers" {
  for_each = toset(["vendor_portal", "admin_console", "admin_agent"])
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.open_llm.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.components[each.value].email}"
}

resource "google_cloud_run_v2_service" "vendor_portal" {
  project  = var.project_id
  name     = "vendor-portal"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.components["vendor_portal"].email
    timeout         = "300s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.environment == "prod" ? 10 : 1
    }

    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.main.connection_name]
      }
    }

    containers {
      image = "${local.ar_prefix}/vendor-portal:${var.image_tag}"
      env {
        name  = "RAW_DOCS_BUCKET"
        value = google_storage_bucket.raw_docs.name
      }
      env {
        name  = "PORTAL_MODE"
        value = var.environment == "prod" ? "production" : "demo"
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "VERTEX_EU_REGION"
        value = var.vertex_eu_region
      }
      env {
        name  = "ENABLE_INLINE_ASSESSMENT"
        value = var.environment == "prod" ? "false" : "true"
      }
      env {
        name  = "CLOUD_SQL_CONNECTION_NAME"
        value = google_sql_database_instance.main.connection_name
      }
      env {
        name  = "DB_PASSWORD"
        value = var.db_password
      }
      env {
        name  = "OPEN_LLM_URL"
        value = google_cloud_run_v2_service.open_llm.uri
      }
      env {
        name  = "OPEN_LLM_MODEL"
        value = "gemma3:4b"
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  depends_on = [google_project_service.enabled, google_project_iam_member.cloudsql_clients]
}

resource "google_cloud_run_v2_service" "admin_console" {
  project  = var.project_id
  name     = "admin-console"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.components["admin_console"].email
    timeout         = "180s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.environment == "prod" ? 5 : 2
    }

    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.main.connection_name]
      }
    }

    containers {
      image = "${local.ar_prefix}/admin-console:${var.image_tag}"
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "VERTEX_EU_REGION"
        value = var.vertex_eu_region
      }
      env {
        name  = "CLOUD_SQL_CONNECTION_NAME"
        value = google_sql_database_instance.main.connection_name
      }
      env {
        name  = "DB_PASSWORD"
        value = var.db_password
      }
      env {
        name  = "OPEN_LLM_URL"
        value = google_cloud_run_v2_service.open_llm.uri
      }
      env {
        name  = "OPEN_LLM_MODEL"
        value = "gemma3:4b"
      }
      env {
        name  = "ADMIN_AGENT_URL"
        value = google_cloud_run_v2_service.admin_agent.uri
      }
      env {
        name  = "ADMIN_AUTH_MODE"
        value = var.enable_iap_lb ? "iap" : (var.environment == "prod" ? "identity_platform" : "demo")
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  depends_on = [google_project_service.enabled, google_project_iam_member.cloudsql_clients]
}

resource "google_cloud_run_v2_service" "admin_agent" {
  project  = var.project_id
  name     = "admin-agent"
  location = var.region
  ingress  = var.environment == "prod" ? "INGRESS_TRAFFIC_INTERNAL_ONLY" : "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.components["admin_agent"].email
    timeout         = "180s"

    scaling {
      min_instance_count = 0
      max_instance_count = var.environment == "prod" ? 5 : 2
    }

    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.main.connection_name]
      }
    }

    containers {
      image = "${local.ar_prefix}/admin-agent:${var.image_tag}"
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "TRUE"
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.vertex_eu_region
      }
      env {
        name  = "AI_ASSESSMENT_KILL_SWITCH"
        value = tostring(var.ai_assessment_kill_switch)
      }
      env {
        name  = "CLOUD_SQL_CONNECTION_NAME"
        value = google_sql_database_instance.main.connection_name
      }
      env {
        name  = "ADK_DB_USER"
        value = "adk_readonly_role"
      }
      env {
        name  = "DB_PASSWORD"
        value = var.db_password
      }
      env {
        name  = "OPEN_LLM_URL"
        value = google_cloud_run_v2_service.open_llm.uri
      }
      env {
        name  = "OPEN_LLM_MODEL"
        value = "gemma3:4b"
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  depends_on = [google_project_service.enabled, google_project_iam_member.cloudsql_clients]
}

# Only admin-console SA can invoke internal admin-agent
resource "google_cloud_run_v2_service_iam_member" "admin_console_invokes_agent" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.admin_agent.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.components["admin_console"].email}"
}

# Cloud Run Job: Assessment Worker (wired with Model Backend + AI Kill Switch)
resource "google_cloud_run_v2_job" "assessment_worker" {
  project  = var.project_id
  name     = "assessment-worker"
  location = var.region

  template {
    template {
      service_account = google_service_account.components["assessment_worker"].email
      timeout         = "1800s"
      containers {
        image = "${local.ar_prefix}/ingestion-worker:${var.image_tag}"
        env {
          name  = "MODEL_BACKEND"
          value = var.model_backend
        }
        env {
          name  = "VERTEX_EU_REGION"
          value = var.vertex_eu_region
        }
        env {
          name  = "AI_ASSESSMENT_KILL_SWITCH"
          value = tostring(var.ai_assessment_kill_switch)
        }
      }
    }
  }
  depends_on = [google_project_service.enabled]
}

# ---------------------------------------------------------------------------
# 7. Cloud Monitoring Alert Policy: DLQ Messages > 0
# ---------------------------------------------------------------------------
resource "google_monitoring_alert_policy" "dlq_non_empty" {
  project      = var.project_id
  display_name = "Supplier Risk — Ingestion DLQ Non-Empty (${var.environment})"
  combiner     = "OR"

  conditions {
    display_name = "Pub/Sub DLQ published messages > 0"
    condition_threshold {
      filter          = "resource.type = \"pubsub_topic\" AND resource.labels.topic_id = \"${google_pubsub_topic.ingestion_dlq.name}\" AND metric.type = \"pubsub.googleapis.com/topic/send_message_operation_count\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "60s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }

  notification_channels = var.alert_notification_channels
  depends_on            = [google_project_service.enabled]
}

# ---------------------------------------------------------------------------
# 8. Optional Enterprise IAP Backend for Admin Console (ADR-0001: enable_iap_lb)
# ---------------------------------------------------------------------------
resource "google_compute_region_network_endpoint_group" "admin_console_neg" {
  count                 = var.enable_iap_lb ? 1 : 0
  project               = var.project_id
  name                  = "admin-console-neg-${var.environment}"
  network_endpoint_type = "SERVERLESS"
  region                = var.region

  cloud_run {
    service = google_cloud_run_v2_service.admin_console.name
  }
}

resource "google_compute_backend_service" "admin_console_iap" {
  count       = var.enable_iap_lb ? 1 : 0
  project     = var.project_id
  name        = "admin-console-iap-backend-${var.environment}"
  protocol    = "HTTPS"
  timeout_sec = 180

  backend {
    group = google_compute_region_network_endpoint_group.admin_console_neg[0].id
  }

  iap {
    enabled              = true
    oauth2_client_id     = var.iap_oauth_client_id
    oauth2_client_secret = var.iap_oauth_client_secret
  }
}
