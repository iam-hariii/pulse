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
failover. This repository does not schedule copies. During recovery stop
both services, preserve the failed volume including WAL files, and restore
into an empty replacement volume. Check integrity, counts, access controls
and a known review before resuming traffic. Replay retained events using
their original IDs, reconcile post-backup reviews separately and measure
actual loss and downtime. Keep the old volume until validation finishes.
