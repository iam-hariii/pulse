mock_provider "google" {}

variables {
  project_id = "pulse-local-check"
}

run "private_foundation" {
  command = plan
  assert {
    condition     = google_storage_bucket.stage.public_access_prevention == "enforced" && google_storage_bucket.stage.uniform_bucket_level_access && !google_storage_bucket.stage.force_destroy
    error_message = "Staging must stay private and protected."
  }
  assert {
    condition     = google_bigquery_table.windows.require_partition_filter && google_bigquery_table.windows.deletion_protection && google_bigquery_table.windows.time_partitioning[0].field == "hour"
    error_message = "Protect the hourly table."
  }
  assert {
    condition     = google_pubsub_topic_iam_member.reject.topic == "pulse-dev-dead" && google_pubsub_subscription_iam_member.receive.subscription == "pulse-dev-source-pull"
    error_message = "Keep dead letters separate from the worker input."
  }
}

run "invalid_environment" {
  command = plan
  variables { environment = "unknown" }
  expect_failures = [var.environment]
}

run "defaults" {
  command = plan
  assert {
    condition     = length(google_compute_instance.host) == 0 && length(google_billing_budget.alerts) == 0
    error_message = "VM and billing alerts must be opt-in."
  }
}

run "opt_in" {
  command = plan
  variables {
    host   = { subnet = "private", zone_suffix = "a", image = "debian-cloud/debian-12" }
    budget = { billing_account = "000000-000000-000000", amount = 100, currency = "INR" }
  }
  assert {
    condition     = length(google_compute_instance.host[0].network_interface[0].access_config) == 0 && google_compute_instance.host[0].deletion_protection && !google_compute_instance.host[0].boot_disk[0].auto_delete
    error_message = "Host must lack a public IP and protect the data disk."
  }
  assert {
    condition     = length(google_billing_budget.alerts[0].threshold_rules) == 3
    error_message = "All spend notification levels must be present."
  }
}

run "monitoring_opt_in" {
  command = plan
  variables { notification_channels = ["projects/pulse-local-check/notificationChannels/123"] }
  assert {
    condition     = length(google_logging_metric.pulse) == 6 && length(google_monitoring_alert_policy.application) == 4 && length(google_monitoring_alert_policy.backlog) == 1
    error_message = "Expected application counters and queue alerts."
  }
}

run "monitoring_off" {
  command = plan
  assert {
    condition     = length(google_logging_metric.pulse) == 0 && length(google_monitoring_alert_policy.application) == 0 && length(google_project_iam_member.agent) == 0
    error_message = "No monitoring resources by default."
  }
}

run "backup_off" {
  command = plan
  assert {
    condition     = length(google_storage_bucket.backups) == 0 && length(google_storage_bucket_iam_member.backup_writer) == 0
    error_message = "Backups must be opt-in."
  }
}

run "private_backup" {
  command = plan
  variables {
    enable_backups = true
    host           = { subnet = "private", zone_suffix = "a", image = "debian-cloud/debian-12" }
  }
  assert {
    condition     = google_storage_bucket.backups[0].public_access_prevention == "enforced" && google_storage_bucket.backups[0].uniform_bucket_level_access && !google_storage_bucket.backups[0].force_destroy && google_storage_bucket.backups[0].name != google_storage_bucket.stage.name && google_storage_bucket_iam_member.backup_writer[0].role == "roles/storage.objectCreator"
    error_message = "Keep review backups private, separate and create-only for the host."
  }
}
