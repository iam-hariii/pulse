# Pulse v1.0 readiness

**Release policy** — The package targets 1.0.0. Check the [release record](https://github.com/iam-hariii/pulse/releases) for publication and validation evidence. A
successful local build or a passing CI workflow alone cannot establish
production readiness.

See the [offline review and draft release notes](offline-review.md).

## Verified evidence

| Area | Evidence |
| --- | --- |
| Sample review | [Recorded walkthrough](media/pulse-demo.webm) and [case study](case-study.md) |
| Live Gemini evaluation | 10 of 11 responses accepted, one timeout with rules fallback. [Results and limitations](gemini-evaluation.md) |
| Local throughput and consistency | [Before and after measurements](../benchmarks/README.md) and concurrent SQLite transaction tests |
| Google Cloud messaging | One temporary source and dead-letter test passed with replay and resource cleanup. [Test implementation](../scripts/check_pubsub.py) |
| Recovery | The local restore drill compared logical contents across 37,960 events. [Recovery procedure](runbooks/reliability.md) |
| Infrastructure and rollout | [Verified CI run on d676dd6](https://github.com/iam-hariii/pulse/actions/runs/48963151681) tested mock plans, protected rollout and rollback. The production job was skipped. |

## Mumbai rehearsal

The [staging report](mumbai-staging.md) records the scope and limitations of
the 12 December rehearsal. [CI on the tested commit](https://github.com/iam-hariii/pulse/actions/runs/49001973363)
passed with no high or critical findings in the scanned image. The cloud
run used a locally built image from that revision.

- [x] Verify authenticated reads and writes, access denial, revocation and recovery after a failed candidate.
- [x] Check managed message replay and cleanup, VM metrics and confirmed email delivery.
- [x] Restore a fresh off-host snapshot with review history and verify its receipt and integrity.

## Remaining gates

- [ ] Require a passing [image scan](security-review.md) on the exact release build. Review the package inventory and any new advisories before tagging.
- [ ] Review [cloud options](cloud-options.md), a real Terraform plan, permissions, region, costs and state storage.
  Obtain approval before provisioning anything billable.
- [ ] Rehearse the deployment workflow with TLS or tunnel access,
  authorization, account revocation and rollback with a real deployment identity.
- [ ] Run sustained managed messaging and mixed API load. Record backlog,
  redelivery, latency and cost. Exercise a backlog alert under load.
- [ ] Enable and verify the [protected backup timer](runbooks/reliability.md#optional-off-host-backup-timer) and restore a scheduled snapshot.
  Compare actual downtime and lost writes against the [proposed objectives](runbooks/reliability.md).
- [x] Scope release decisions to rules with human approval. Gemini remains experimental.
- [x] Apply [MIT](../LICENSE) to original code and exclude historical data and media from release builds. See [scope](../NOTICE).
- [ ] Confirm the intended release scope, update package metadata and change
  notes, rerun the checks on that exact commit and obtain release approval
  before creating a tag.

## Independent backup drill

Run from the repository root on a separate recovery host with the Google Cloud
CLI and read access to the backup bucket. Save one trusted backup_complete
JSON log record in receipt.json. Use the original record from the publisher,
not a receipt reconstructed from the bucket. Supply the bucket independently.

```sh
python -m scripts.verify_backup receipt.json "$BACKUP_BUCKET"
```

The command downloads only the matching manifest and sibling database, checks
the receipt hash, restores to a temporary directory, verifies SQLite integrity
and row counts including review history, then removes the temporary files.
A failure exits nonzero. Keep the restore_verified JSON in the drill record.
Its elapsed time covers downloading and restoring. Snapshot age measures time
since backup started. Measure actual service downtime and missed writes in
staging separately. This command never switches the running service.

## Candidate changes

1.0.0rc1 adds the independent drill and corruption tests to the rules-based
review workflow. Existing backup receipts and database schemas are unchanged.
No migration is required. Keep the prior image available for rollback.
The candidate is for private validation pending the gates above.

## Local preflight

Start with the [fresh checkout instructions](../README.md) and use the
activated Python environment. Run these from the project root.

```sh
python -m pytest -q
node tests/review.cjs
python -m scripts.check_http
python -m scripts.evaluate_ai
python -m scripts.recovery drill data/generated/payments.sqlite
python -m scripts.benchmark --events 100000 --repeats 12
terraform -chdir=infrastructure/terraform init -backend=false -lockfile=readonly
terraform -chdir=infrastructure/terraform validate
terraform -chdir=infrastructure/terraform test
```

Record the commit, environment, test counts, benchmark files, CI URL and
unresolved findings with the release decision. The [release runbook](runbooks/release.md)
describes the separate manual deployment gate.
