# Pulse v1.0 readiness

**Decision — hold the release.** The package metadata is 1.0.0rc1. A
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

## Remaining gates

- [ ] Review the [security assessment](security-review.md) and latest image report and resolve or document acceptance of
  remaining risks. The 6624832 run listed 47 high-severity package findings across 11 distinct vulnerability IDs
  without fixes. Check the current artifact before making a release decision.
- [ ] Review [cloud options](cloud-options.md), a real Terraform plan, permissions, region, costs and state storage.
  Obtain approval before provisioning anything billable.
- [ ] Rehearse the protected release in staging. Check TLS or tunnel access,
  authorization, account revocation and rollback with a real deployment identity.
- [ ] Run sustained managed messaging and mixed API load. Record backlog,
  redelivery, latency and cost. Confirm monitoring and alert delivery.
- [ ] Enable and verify the [protected backup timer](runbooks/reliability.md#optional-off-host-backup-timer) and time an independent restore.
  Compare actual downtime and lost writes against the [proposed objectives](runbooks/reliability.md).
- [x] Scope release decisions to rules with human approval. Gemini remains experimental.
- [ ] Review the rights to distribute code, sample data and media before a
  public release. No open-source license has been selected.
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
