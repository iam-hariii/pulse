variable "enable_backups" {
  description = "Provision a separate destination for protected SQLite snapshots."
  type        = bool
  default     = false
}

resource "google_storage_bucket" "backups" {
  count                       = var.enable_backups ? 1 : 0
  name                        = "${var.project_id}-${local.name}-backups"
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

resource "google_storage_bucket_iam_member" "backup_writer" {
  count  = var.enable_backups && var.host != null ? 1 : 0
  bucket = google_storage_bucket.backups[0].name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.identity["worker"].email}"
}

output "backup_bucket" {
  value = var.enable_backups ? google_storage_bucket.backups[0].name : null
}
