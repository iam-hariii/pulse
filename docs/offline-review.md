# Offline release review

Reviewed on 12 December 2026 against application commit 6624832 on Windows
with Python 3.11.9 and SQLite 3.45.1. The release scope is rules with human
approval. Build with python -m scripts.build. Leave --configured-provider
off and omit model credentials. Gemini is experimental. The 11 sample cases
measure agreement only. Revisit independent labels before enabling model decisions.

## Local evidence

The local regression suite passed 1,058 tests including the short mixed
workload and rules-only decision checks.

- [Baseline](../benchmarks/offline-baseline.json) used 100,000 events and
  12 repeats. Replay produced 100,000 duplicates. At 16 clients the warm
  read p95 was 27.86 ms. These reads benefit from caching.
- [Mixed workload](../benchmarks/mixed.json) used python -m scripts.mixed_load
  on an isolated loopback server with one request handler. After seeding
  10,000 rows, one producer and four viewers made 120 scheduled bursts over
  119.159 seconds. All 120 writes and 480 timed reads succeeded. Read p95
  was 136.83 ms and write p95 was 122.42 ms. Each response matched either
  the preceding or the new committed window. An extra final read matched
  the final state. The restore verified 10,120 events and zero rejects.
- A separate drill restored 37,960 events with matching logical contents.
  Backup took 0.297 s and restore 0.219 s. Neither drill measured remote
  replication lag or host replacement. Both databases had zero review rows.
- Dashboard and loopback smoke checks passed. One cold windows request
  took 1.066 seconds at the server. Include cold starts in staging measurements.
  Offline evaluation passed 132 checks. Terraform validated and all eight
  mock tests passed. Docker Desktop was unavailable locally. The previous
  [image run](https://github.com/iam-hariii/pulse/actions/runs/48993964616)
  covered the application before these test and documentation changes.

## Image review

The linked run's Trivy artifact reported 47 high findings, no critical
findings and no fixed versions for the following groups. Counts are package
matches. All findings remain open. The following controls reduce exposure
but do not establish that a vulnerability is unreachable.

| Component | IDs | Matches | Assessment and control |
| --- | --- | ---: | --- |
| util-linux | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | 36 | Mount and namespace operations. Preserve non-root execution, dropped capabilities and no privilege escalation. Forbid privileged overrides. |
| ncurses | CVE-2025-69720 | 4 | Terminal handling. Keep the service noninteractive and exclude user-supplied terminal definitions. |
| SQLite | CVE-2026-119373, CVE-2026-119374, CVE-2026-119379 | 3 | Database is in direct use. No FTS5 or session changeset feature identified in the application. Restrict restore inputs to trusted backups with independently verified digests. |
| systemd | CVE-2026-16742 | 2 | Home record handling. No home management service in the application startup commands. Keep host services isolated. |
| ACL | CVE-2026-54369 | 1 | Filesystem permissions. Retain the read-only root and restrict writes to trusted state and temporary paths. |
| Perl | CVE-2026-9538 | 1 | Archive handling. Build uses Python ZIP extraction. Do not accept untrusted archives. |

Rebuild and rescan the exact candidate after base image updates. Verify
runtime controls in staging. Hold production until the maintainer reviews
any remaining findings and records remediation or explicit acceptance.
Passing the scan job alone does not constitute acceptance.

## Distribution review

- The original code has no selected public reuse license. Preserve existing
  terms until ownership and license scope are confirmed. The working tree
  and existing history remain intact.
- fixtures/sample.zip includes synthetic replay data, two raw aggregate CSVs
  and derived historical tables. The historical source is the
  [GA4 sample](https://developers.google.com/analytics/bigquery/web-ecommerce-demo-dataset).
  Record redistribution permission or replace derived data with independently
  generated fixtures before distributing a release archive. The Dockerfile
  embeds the archive, so this applies to the image too.
- docs/media/dashboard.png and docs/media/pulse-demo.webm display sample
  outputs. Confirm the content and recording rights or regenerate them with
  cleared fixtures. Check historical public copies separately.
- Check [local dependency metadata](dependency-inventory.csv) against the
  final image and retain applicable notices. The local environment includes
  development tooling and excludes Linux base packages. Resolve missing
  license metadata and review the exact release image before redistribution.

## Draft release notes

Pulse combines event replay, revenue windows, rule-based recommendations,
human review, authenticated API access, monitoring and verified SQLite
recovery. The supported demonstration uses sample data. Cloud performance,
alert delivery, off-host recovery and production rollback remain unverified.
Keep the release disabled and defer version changes and tagging until approval.
