# Pulse reliability and incident response

## Measurement

Proposed rolling 30-day targets are 99.9% successful eligible requests
and 95% of successes completed within 1,000 ms. Eligible traffic excludes
health probes and 4xx responses. Success means a response below 400.
Timing ends when the WSGI application produces its body. Network latency
and periods without telemetry are outside this measurement. No observations
means unknown. Check independent reachability before claiming availability.

For a selected period of raw JSON lines from one API host, run

    python -m scripts.service_levels api.jsonl --environment dev

Combine relevant rotations once each. The command measures the supplied
interval. Review the dates and check for gaps first. For the cloud counters
use 1 minus errors divided by requests and 1 minus slow divided by
(requests minus errors), summed over the same period and environment.

## Enable on a private Compute Engine host

1. Set notification_channels in Terraform to existing verified Monitoring
   channel resource names in the same project. Review the plan. With an
   optional Terraform host this grants its identity log and metric writing
   permissions. On an existing host verify equivalent permissions separately.
2. Set PULSE_ENVIRONMENT to the Terraform environment. On the Linux VM
   create /var/log/pulse writable by container UID 10001 and readable by the
   Ops Agent. Merge infrastructure/ops-agent.yaml into the installed agent
   configuration and restart the agent. Keep the access and review audit
   logs separate from this pipeline.
3. Use the [protected Compose setup](../operations.md#protected-single-host-review) and include
   -f compose.monitoring.yaml last. Run the API health check and an
   authenticated request. Check api.jsonl and the parsed jsonPayload fields
   service, environment, event, status and duration_ms in Cloud Logging.
   The files rotate at 10 MiB with four archives per process.
4. Verify counter increments, send a test notification to the on-call
   destination in staging and confirm receipt and closure. Missing samples
   do not trip threshold policies. Monitor the VM and log pipeline separately.

## Triage

For any alert record UTC onset, environment, deployed revision, impact and
on-call owner. Check host disk space, container health, agent status and
recent changes. Escalate unresolved impact after 15 minutes. Do not copy
tokens, review notes or raw payment messages into incident reports.

| Trigger | Action |
| --- | --- |
| 5 server errors or 10 slow successes within five minutes per VM | Check API health, SQLite contention and disk latency. Pause ingestion if necessary and roll back a correlated image change. |
| 3 acknowledged batches with rejects in five minutes | Inspect rejection reasons and the producer schema. Preserve dead letters and follow the [replay procedure](../operations.md#dead-letter-delivery-and-recovery). |
| 1 exhausted retry in five minutes | Check worker restarts, disk, Pub/Sub permissions and connectivity. Publication can repeat after lost acknowledgements. |
| Oldest source message over 300 seconds for five minutes | Check subscriber throughput and quota. Restore the consumer before retention expires. Verify backlog drains and duplicates remain bounded. |

Confirm normal request traffic, ingestion and alert resolution before closing.
Record the incident duration and follow-up owner. Counts apply per time
series. A batch is logged after acknowledgement, so retry duplicates can
change its inserted count. Do not infer unique payments from log counters.

## SQLite backup and recovery

Run from the checkout or inside the API container with a private backup
directory mounted on a filesystem supporting hard links. Use fresh names.

    python -m scripts.recovery backup data/generated/payments.sqlite backups/snapshot.sqlite
    python -m scripts.recovery restore backups/snapshot.sqlite backups/recovered.sqlite --sha256 SAVED_HASH
    python -m scripts.recovery drill data/generated/payments.sqlite

Store the printed backup digest independently from the protected off-host
copy. The drill uses temporary files and compares logical contents. SQLite
can change physical page metadata when copying. Preserve the matching
release, contexts and account configuration separately. Backups include
review notes and must receive the same access controls as the live database.

Proposed objectives are at most one hour of lost writes and service restored
within 30 minutes. These depend on scheduled off-host copies and tested
failover. The optional timer below must be installed and tested on a host. During recovery stop
both services, preserve the failed volume including WAL files, and restore
into an empty replacement volume. Check integrity, counts, access controls
and a known review before resuming traffic. Replay retained events using
their original IDs, reconcile post-backup reviews separately and measure
actual loss and downtime. Keep the old volume until validation finishes.

## Optional off-host backup timer

The repository includes Linux systemd units for a private API host. No
timer is enabled by Terraform. Leave the units disabled until the storage
destination and billing are approved. The packaged defaults assume a
rootful Docker installation, project pulse and the protected Compose volume.

1. Set enable_backups to true in a reviewed Terraform plan. The separate
   private bucket expires objects after 30 days. For the optional VM the
   attached identity gets object creation only on this bucket. On an existing
   VM arrange the same access. All processes using the host identity share
   its grants. Use a separate authorized reader for restoration.
2. Install Python 3.11 and gcloud on the VM. Place the reviewed scripts/offsite.py
   and scripts/recovery.py under /opt/pulse/scripts. Make the code read-only
   to the unprivileged pulse-backup user. Ensure the user can read the
   database and active WAL sidecars through the read-only bind mount. Verify
   the source directory using docker volume inspect pulse_protected_state.
   Adjust BindReadOnlyPaths if the mount point differs. Never target the demo.
3. Write PULSE_BACKUP_BUCKET=BUCKET_NAME in /etc/pulse/backup.env using
   the Terraform backup_bucket output without a URI scheme. Use the VM
   identity. Do not place credentials in this file. Install both pulse-backup
   units from infrastructure in /etc/systemd/system and reload systemd.
4. Run systemctl start pulse-backup.service once. Verify the receipt in
   journalctl -u pulse-backup.service and save its digest independently.
   Download both objects as the restore operator. Verify the receipt and
   manifest agree. Run the restore command above with the saved digest
   and a fresh destination. Check a known decision against its audit record.
5. After a successful rehearsal, enable pulse-backup.timer with systemctl
   enable --now. Check systemctl list-timers and verify two consecutive
   receipts. The schedule is twice hourly in UTC with up to one minute
   of jitter. Configure an independent freshness alert for missing receipts
   before relying on the one-hour recovery objective.

Only a manifest published after the SQLite object indicates a complete
upload. Ignore orphan objects and investigate missing receipts. A timeout
can leave a completed upload without a local receipt. Do not overwrite
previous snapshots. A local test exercises manifest ordering, failed uploads
and restoration with a simulated object store. It cannot verify remote IAM,
host permissions, network access or recovery time after a real outage.

## Independent backup freshness

On a separate monitoring host, schedule the following command every five
minutes with a read-only identity able to list the dedicated bucket and
read its manifests. Keep this identity separate from the upload service.
The check lists the snapshots prefix and reads one manifest per poll.
Account for storage operations and verify the monitoring host clock.

```sh
python -m scripts.backup_freshness "$PULSE_BACKUP_BUCKET"
```

Route exit 1 to the backup operator at 45 minutes. Exit 2 means the latest
complete pair is at least an hour old or no pair was listed. Page on exit 2,
exit 3 (unknown), other execution errors, or ten minutes without a check.
Inspect the timer, journal and storage access before retrying. Avoid deleting
or overwriting any existing object. In staging, test notification delivery
with a dedicated empty prefix or bucket, then confirm the next successful
backup clears the alert. Listing failures can produce unknown even when the
bucket is empty.

Age uses snapshot start time. This check does not fetch database contents,
authenticate a receipt or prove recoverability. Continue independent restores
using the trusted publisher receipt and scripts.verify_backup. Monitor
receipt forwarding separately.
