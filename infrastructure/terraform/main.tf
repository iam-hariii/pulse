resource "google_project_service" "api" {
  for_each           = toset(["pubsub.googleapis.com", "bigquery.googleapis.com", "storage.googleapis.com", "artifactregistry.googleapis.com", "secretmanager.googleapis.com", "iam.googleapis.com"])
  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "identity" {
  for_each   = toset(["worker", "loader"])
  account_id = "${local.name}-${each.key}"
  depends_on = [google_project_service.api]
}

resource "google_pubsub_topic" "events" {
  for_each = toset(["source", "dead"])
  name     = "${local.name}-${each.key}"
  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
  depends_on = [google_project_service.api]
}

resource "google_pubsub_subscription" "queue" {
  for_each                   = google_pubsub_topic.events
  name                       = "${each.value.name}-pull"
  topic                      = each.value.id
  ack_deadline_seconds       = 120
  message_retention_duration = each.key == "dead" ? "1209600s" : "604800s"
  expiration_policy { ttl = "" }
  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
}

resource "google_pubsub_subscription_iam_member" "receive" {
  subscription = google_pubsub_subscription.queue["source"].name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:${google_service_account.identity["worker"].email}"
}

resource "google_pubsub_topic_iam_member" "reject" {
  topic  = google_pubsub_topic.events["dead"].name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${google_service_account.identity["worker"].email}"
}

resource "google_storage_bucket" "stage" {
  name                        = "${var.project_id}-${local.name}-stage"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  lifecycle_rule {
    action { type = "Delete" }
    condition { age = 30 }
  }
  depends_on = [google_project_service.api]
}

resource "google_bigquery_dataset" "analytics" {
  dataset_id                 = local.dataset
  location                   = var.region
  delete_contents_on_destroy = false
  depends_on                 = [google_project_service.api]
}

resource "google_bigquery_table" "windows" {
  dataset_id          = google_bigquery_dataset.analytics.dataset_id
  table_id            = "payment_windows"
  schema              = file("${path.module}/../../warehouse/schemas/payment_windows.json")
  deletion_protection = true
  clustering          = ["tenant", "region", "currency"]
  time_partitioning {
    type  = "DAY"
    field = "hour"
  }
  require_partition_filter = true
}

resource "google_storage_bucket_iam_member" "read" {
  bucket = google_storage_bucket.stage.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.identity["loader"].email}"
}

resource "google_bigquery_table_iam_member" "write" {
  dataset_id = google_bigquery_table.windows.dataset_id
  table_id   = google_bigquery_table.windows.table_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.identity["loader"].email}"
}

resource "google_project_iam_member" "jobs" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.identity["loader"].email}"
}

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = local.name
  format        = "DOCKER"
  docker_config { immutable_tags = true }
  depends_on = [google_project_service.api]
}

resource "google_secret_manager_secret" "gemini" {
  secret_id = "${local.name}-gemini"
  replication {
    user_managed {
      replicas { location = var.region }
    }
  }
  depends_on = [google_project_service.api]
}

output "worker_environment" {
  value = {
    PULSE_SUBSCRIPTION      = google_pubsub_subscription.queue["source"].id
    PULSE_DEAD_LETTER_TOPIC = google_pubsub_topic.events["dead"].id
  }
}
output "image" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}/pulse"
}
output "stage" { value = google_storage_bucket.stage.url }
output "table" { value = "${var.project_id}:${local.dataset}.${google_bigquery_table.windows.table_id}" }
