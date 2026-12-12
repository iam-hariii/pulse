# Pulse security review

**Release decision — hold.** This review covers the tracked configuration,
local application tests and GitHub repository metadata. No cloud
deployment or live IAM changes were made.

## Image findings

The current image uses Alpine Linux with package upgrades, binary Python
dependencies and a non-root runtime. CI requires both OS and language package
inventories and fails on any high or critical finding, including findings
without fixes. Retain trivy.json with the release evidence. A clean report
describes the scanner's coverage at build time. Distribution advisory feeds
differ, so review SQLite and other shared components on every rebuild.

### Previous Debian image

The [scan at 7904107](https://github.com/iam-hariii/pulse/actions/runs/48966469215)
reported 47 high-severity package findings across 11 IDs. The report supplied
no fixed versions. Repeated packages inflate the row count. No finding was
suppressed or accepted as safe.

| Package group | Rows | Review action |
| --- | ---: | --- |
| bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount, util-linux | 36 | Four IDs affect nine packages. Rebuild when the Debian feed changes. Avoid granting mount or administrative capabilities. |
| libsqlite3-0 | 3 | The app uses SQLite directly. Accept only trusted snapshots and validate provenance before restore. Prioritize available fixes. |
| libncursesw6, libtinfo6, ncurses-base, ncurses-bin | 4 | Reassess runtime package requirements on the next base image update. |
| libsystemd0, libudev1 | 2 | Keep host devices and system services outside the container. |
| libacl1, perl-base | 2 | Recheck the deferred Perl fix and ACL library status with each release. |

The scan covers the release image. Package presence alone does not establish
reachability. Review the latest artifact before approval. The current workflow blocks all high and critical findings. Other outstanding risks require an explicit
release decision. A filesystem secret scan checks the working tree in CI.
It does not audit historical commits, runtime credentials or cloud secrets.

## Deployment controls

The public repository protects main with required CI checks. Production allows protected branches only and disallows administrator bypass. Keep PULSE_RELEASE_ENABLED disabled until an independent required reviewer and prevention of self-review are verified and the release is approved. Require independent review of workflow changes before rollout. The deployment job verifies
those environment fields and the protected main ref before Google authentication.
If reading protection settings fails the job stops. Rehearse this with the
actual workflow identity in staging. A repository-side check cannot prevent
changes by someone who can modify an unprotected workflow. Enforce the trust
boundary independently through GitHub settings and Google federation policy.
Workflow actions are pinned to commits. Review and refresh the pins periodically.

## Application and identity

- Compose drops all capabilities, blocks privilege escalation and mounts a
  read-only root with bounded temporary space. Database and optional log
  mounts stay writable. The worker and API share the protected volume. Keep
  the host restricted to one trusted team. The base Compose demo is unauthenticated.
- The HTTP dashboard permits only its generated script and style hashes.
  Protected mode still requires TLS or a private tunnel. Keep generated
  account digests out of source control and control access to backups.
- Terraform scopes subscriber access to the source subscription, publisher
  access to the reject topic and optional backup creation to a separate
  bucket. The loader reads the staging bucket, edits one warehouse table
  and runs project-level jobs. No service account keys or secret values
  are provisioned. These are planned grants. Live effective permissions
  and inherited roles have not been audited.
- The optional VM shares a host identity across processes. For workloads
  with different trust levels, isolate the worker, API and backup writer
  before exposing real data. Rehearse account revocation and audit access
  with staging identities. Do not use customer data for this demo.
