variable "host" {
  description = "Optional existing private subnet, zone suffix and approved Debian 12 image."
  type        = object({ subnet = string, zone_suffix = string, image = string })
  default     = null
}

resource "google_project_service" "compute" {
  count              = var.host == null ? 0 : 1
  service            = "compute.googleapis.com"
  disable_on_destroy = false
}

resource "google_artifact_registry_repository_iam_member" "pull" {
  count      = var.host == null ? 0 : 1
  location   = var.region
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.identity["worker"].email}"
}

resource "google_compute_instance" "host" {
  count               = var.host == null ? 0 : 1
  name                = "${local.name}-host"
  zone                = "${var.region}-${var.host.zone_suffix}"
  machine_type        = "e2-medium"
  deletion_protection = true
  can_ip_forward      = false
  boot_disk {
    auto_delete = false
    initialize_params {
      image = var.host.image
      size  = 30
      type  = "pd-balanced"
    }
  }
  network_interface {
    subnetwork = var.host.subnet
  }
  metadata = {
    enable-oslogin         = "TRUE"
    block-project-ssh-keys = "TRUE"
  }
  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }
  service_account {
    email  = google_service_account.identity["worker"].email
    scopes = ["cloud-platform"]
  }
  depends_on = [google_project_service.compute, google_artifact_registry_repository_iam_member.pull]
}

variable "budget" {
  description = "Optional monthly project alert in whole billing currency units."
  type        = object({ billing_account = string, amount = number, currency = string })
  default     = null
  validation {
    condition     = var.budget == null ? true : (var.budget.amount > 0 && floor(var.budget.amount) == var.budget.amount && can(regex("^[A-Z]{3}$", var.budget.currency)))
    error_message = "Provide a positive whole budget, and uppercase currency code."
  }
}

resource "google_project_service" "billing" {
  count              = var.budget == null ? 0 : 1
  service            = "billingbudgets.googleapis.com"
  disable_on_destroy = false
}

resource "google_billing_budget" "alerts" {
  count           = var.budget == null ? 0 : 1
  billing_account = var.budget.billing_account
  display_name    = "${var.project_id} monthly spend"
  budget_filter {
    projects        = ["projects/${data.google_project.target[0].number}"]
    calendar_period = "MONTH"
  }
  amount {
    specified_amount {
      currency_code = var.budget.currency
      units         = tostring(var.budget.amount)
    }
  }
  dynamic "threshold_rules" {
    for_each = [0.5, 0.9, 1.0]
    content {
      threshold_percent = threshold_rules.value
      spend_basis       = "CURRENT_SPEND"
    }
  }
  depends_on = [google_project_service.billing]
}
data "google_project" "target" {
  count      = var.budget == null ? 0 : 1
  project_id = var.project_id
}
