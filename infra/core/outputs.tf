output "raw_docs_bucket" {
  value = google_storage_bucket.raw_docs.name
}

output "artifact_registry_repo" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.containers.repository_id}"
}

output "vendor_portal_url" {
  value = google_cloud_run_v2_service.vendor_portal.uri
}

output "admin_console_url" {
  value = google_cloud_run_v2_service.admin_console.uri
}

output "admin_agent_url" {
  value = google_cloud_run_v2_service.admin_agent.uri
}

output "cloud_sql_connection_name" {
  value = google_sql_database_instance.main.connection_name
}

output "dlq_topic_id" {
  value = google_pubsub_topic.ingestion_dlq.id
}
