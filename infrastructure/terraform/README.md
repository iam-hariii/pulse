# Pulse cloud foundation

Run Terraform in this directory. The default environment is dev in Mumbai
(asia-south1). Choose a separate project and state per environment. Review
data residency, region availability and existing resource names first.

## Local checks

    terraform init -backend=false -input=false -lockfile=readonly
    terraform fmt -check
    terraform validate
    terraform test

The tests use a mocked Google provider and synthetic project IDs. They do
not establish that IAM, quotas, billing or live deployment will succeed.
The plugin download needs registry access on the first run.

## Before provisioning

Use an approved remote state backend with restricted access and versioning
before shared deployment. The default backend here is local. Keep state,
saved plans, credentials and private variable files out of Git. Authenticate
using application default credentials or workload identity. The project
needs billing and Service Usage access. Review existing resources for import
instead of recreating them. For a separately authorized cloud review, run

    terraform plan -var="project_id=pulse-revenue-intel-2026" -out=review.tfplan

Review the plan before applying. A real apply enables APIs, creates billable
resources and grants additive IAM roles. Enabled APIs remain after teardown.
The private stage bucket expires objects after 30 days. The warehouse table
and optional VM have deletion protection. Back up data before any teardown.
Retained boot disks and soft-deleted objects can continue incurring charges.

## Optional settings

Both settings default to null. Example inputs for a private .tfvars file

    budget = {
      billing_account = "REPLACE_WITH_BILLING_ACCOUNT_ID"
      currency = "INR"
      amount = 1000
    }
    host = {
      subnet = "REPLACE_WITH_PRIVATE_SUBNET_SELF_LINK"
      zone_suffix = "a"
      image = "REPLACE_WITH_APPROVED_DEBIAN_12_IMAGE_SELF_LINK"
    }

Budget notifications use the billing currency and cover all project spend.
They alert at 50%, 90% and 100% and cannot stop spending. Verify recipients
and billing permissions. The VM has no public address. Supply a subnet with
Private Google Access, controlled egress for package installation and a
private SSH path with OS Login. This module creates no inbound firewall rule.

## Application rollout

The optional VM is an empty single-host target. Install Docker and Compose
on the approved image. Push the tested application to the image output
using a unique Git revision tag and a separate release identity. Configure
the VM Docker credential helper for the regional registry. Copy compose.yaml and compose.protected.yaml
to the VM. Override both service images with the same immutable digest and
set both keys from terraform output -json worker_environment in the host
environment. Create secrets/accounts.json using the [protected review instructions](../../docs/operations.md#protected-single-host-review).
Use docker compose -f compose.yaml -f compose.protected.yaml --profile stream up --no-build -d --wait.
Keep port 8765 on loopback and use a private tunnel. The two containers share
the VM identity and SQLite volume. Limit this configuration to trusted
single-operator use. Snapshot the disk before upgrades and test restores.

The worker can read only its input subscription and publish rejects to the
dead-letter topic under these grants. A separate producer needs source
publishing permission. Assign dead-letter review access separately. Secret
Manager contains only an empty regional secret. No secret value, service
account key or AI secret access is provisioned.

## Analytics snapshot

From the repository root, after building Pulse, run

    python -m scripts.export_windows data/generated/windows.jsonl

Use a fresh filename per snapshot. The export contains UTC hourly aggregates
with a 25% recovery scenario. It excludes customer and event IDs. The stage
and table outputs identify the private bucket and partitioned destination.
Use a separately authorized uploader with object creation access. The loader
identity can read staged objects, run BigQuery jobs and edit the target table.
Validate each snapshot before loading. Each export is a full snapshot, so
appending repeated exports would double count. No upload or load runs during
local verification. Filter on hour in warehouse queries.
