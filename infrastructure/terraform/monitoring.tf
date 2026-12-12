variable "notification_channels" {
  description = "Existing verified Cloud Monitoring channel resource names. Empty disables monitoring resources."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for id in var.notification_channels : can(regex("^projects/[^/]+/notificationChannels/[0-9]+$", id))])
    error_message = "Use full Monitoring channel names."
  }
}

locals {
  observe = length(var.notification_channels) > 0
  log_filters = {
    requests  = "jsonPayload.event=\"request\" AND jsonPayload.route!=\"/health\" AND (jsonPayload.status<400 OR jsonPayload.status>=500)"
    errors    = "jsonPayload.event=\"request\" AND jsonPayload.status>=500 AND jsonPayload.route!=\"/health\""
    slow      = "jsonPayload.event=\"request\" AND jsonPayload.duration_ms>1000 AND jsonPayload.status<400 AND jsonPayload.route!=\"/health\""
    rejects   = "jsonPayload.event=\"batch\" AND jsonPayload.rejected>0"
    retries   = "jsonPayload.event=\"retry\""
    exhausted = "jsonPayload.event=\"exhausted\""
  }
}

resource "google_project_service" "observability" {
  for_each           = local.observe ? toset(["logging.googleapis.com", "monitoring.googleapis.com"]) : toset([])
  service            = each.key
  disable_on_destroy = false
}

resource "google_project_iam_member" "agent" {
  for_each   = local.observe && var.host != null ? toset(["roles/logging.logWriter", "roles/monitoring.metricWriter"]) : toset([])
  project    = var.project_id
  role       = each.key
  member     = "serviceAccount:${google_service_account.identity["worker"].email}"
  depends_on = [google_project_service.observability]
}

resource "google_logging_metric" "pulse" {
  for_each   = local.observe ? local.log_filters : {}
  name       = "${local.name}-${each.key}"
  filter     = "resource.type=\"gce_instance\" AND jsonPayload.service=\"pulse\" AND jsonPayload.environment=\"${var.environment}\" AND ${each.value}"
  depends_on = [google_project_service.observability]
}

resource "google_monitoring_alert_policy" "application" {
  for_each              = local.observe ? { errors = 4, exhausted = 0, rejects = 2, slow = 9 } : {}
  display_name          = "${local.name} ${each.key} in five minutes"
  combiner              = "OR"
  notification_channels = var.notification_channels
  documentation {
    content   = "Follow docs/runbooks/reliability.md for ${each.key}. Check recent revisions and isolate affected traffic."
    mime_type = "text/markdown"
  }
  conditions {
    display_name = "More than ${each.value} ${each.key}"
    condition_threshold {
      filter          = "resource.type=\"gce_instance\" AND metric.type=\"logging.googleapis.com/user/${google_logging_metric.pulse[each.key].name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = each.value
      duration        = "0s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
}

resource "google_monitoring_alert_policy" "backlog" {
  count                 = local.observe ? 1 : 0
  display_name          = "${local.name} stalled source subscription"
  notification_channels = var.notification_channels
  combiner              = "OR"
  conditions {
    display_name = "Oldest message exceeds 300 seconds for five minutes"
    condition_threshold {
      filter          = "resource.type=\"pubsub_subscription\" AND resource.label.subscription_id=\"${google_pubsub_subscription.queue["source"].name}\" AND metric.type=\"pubsub.googleapis.com/subscription/oldest_unacked_message_age\""
      comparison      = "COMPARISON_GT"
      threshold_value = 300
      duration        = "300s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MAX"
      }
    }
  }
  depends_on = [google_project_service.observability]
}
