# Pulse | Mumbai staging record

**12–13 December 2026 IST · Release candidate 1.0.0rc1 · [e4192aa](https://github.com/iam-hariii/pulse/commit/e4192aa9995bf4dfb67c8101584af977af3749b5)**

## What ran

One temporary e2-medium VM in asia-south1-a used Container-Optimized OS, a 20 GB auto-delete disk, private Google access and no public address. The maximum run duration was 30 minutes. A startup failure required a reset. The second boot verified the transferred image checksum. Tests ran inside the isolated container against loopback. The cloud resources were created directly through Google APIs and the CLI, outside Terraform.

| Validation | Evidence |
| --- | --- |
| Protected API | Anonymous access returned 401. A viewer write returned 403. One reviewer decision persisted after restart and a revoked viewer returned 401. |
| Mixed workload | 60 rounds, two reads and one write per round. 120 reads and 60 inserts succeeded. Combined 95th percentile was 148 ms. |
| Pub/Sub | A separate client used managed topics and subscriptions. One insert, one duplicate and one malformed message. Dead-letter content and corrected replay verified. Both topics and both subscriptions removed. |
| Backup | A one-time SQLite snapshot and manifest were uploaded to a private bucket. Freshness check reported healthy at 16 seconds. |
| Independent restore | Download and restore took 5.906 seconds. Receipt digest, integrity and counts matched. 38,020 events, zero rejects, one review and one audit record. |
| Rollback drill | A deliberately failing container exited with status 1. The script restarted the previous container and verified the review and revocation. |
| Monitoring | 31 CPU samples, mean 5.15%, peak 42.55%. An email alert policy was configured. The recipient confirmed inbox delivery on 13 December. |

## Cleanup verified 13 December

The VM, boot disk, subnet, network, storage bucket, temporary service account, alert policy and email channel all returned absent. Three staged objects were deleted. Billing reconciliation is tracked privately.

## Release limits

No live external TLS or tunnel, production workflow deployment, timed recurring backup, or sustained end-to-end Pub/Sub backlog test was demonstrated. The restore measurement excludes service cutover. This record does not authorize production deployment or tagging.
