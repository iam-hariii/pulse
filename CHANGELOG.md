# Changelog

## 1.0.0

Pulse supports human-reviewed, rule-based revenue incident decisions. The
Python library and private, single-host demonstration use Python 3.11.
The synthetic Docker demo generates three independent cases. The research
replay remains separate. Gemini is experimental and requires explicit opt-in.

- Replay payment events with duplicate detection and dead-letter handling.
- Review incidents through role-restricted endpoints with an audit trail.
- Validate monitored rollout, rollback and SQLite backup receipts.
- Reconcile package and runtime versions and ship MIT and exclusion notices.

### Upgrade and recovery

Start the synthetic demonstration with a fresh Compose project. Preserve old
volumes with their matching image and retain a verified snapshot before
migration. Rollback changes the image only. Restore data independently when
needed. See the [release runbook](docs/runbooks/release.md).

### Scope

The private deployment requires a secure tunnel or TLS. SQLite is single-host
storage. This release makes no high-availability or automated financial
decision guarantee. The MIT grant covers original software. See [NOTICE](NOTICE)
for exclusions. Distribute the library wheel separately from research assets.
