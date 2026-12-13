# Protected API release

Pushes and pull requests run tests, a recovery drill, Terraform mock plans
and a disposable Docker Compose rollout on GitHub-hosted Linux. The rollback
drill deliberately starts a demo-only candidate on loopback using synthetic
data. It must fail the anonymous access check, return exit code 2 and restore
the original protected image ID. Trivy reports high and critical findings in
the seven-day image-vulnerabilities artifact. All high and critical findings block release. Review all other findings and stale dependencies before approval.

## Bootstrap outside CI

This workflow covers a private API-only Compose project named pulse. A worker
container in that project blocks rollout. Coordinate worker changes separately.
The workflow does not provision infrastructure or change Terraform state.

1. Create the GitHub production environment with required reviewers, prevent
   self-approval and choose protected branches only and protect main. Keep releases
   disabled if these controls are unavailable.
2. Configure Google workload identity federation for this repository,
   main, the production environment and this workflow only. Give the
   dedicated deployer repository-scoped Artifact Registry publishing,
   IAP tunnel and OS Login access to the intended VM. Docker access on
   that VM is privileged. Use a dedicated host and no static cloud keys.
3. Configure GitHub environment variables GCP_WIF_PROVIDER, GCP_DEPLOYER,
   GCP_PROJECT, GCP_ZONE, PULSE_HOST and PULSE_IMAGE. Use the untagged
   Terraform image output. Set PULSE_RELEASE_ENABLED to true only after
   approval controls and a staging rehearsal are in place. Check the
   [security review](../security-review.md) for the fail-closed environment check.
4. Prepare /opt/pulse on the host with reviewed compose.yaml,
   compose.protected.yaml, compose.release.yaml, compose.monitoring.yaml,
   scripts/rollout.sh and secrets/accounts.json. Set PULSE_ENVIRONMENT
   in the host .env and follow the monitoring runbook. Check Docker auth
   for Artifact Registry under the SSH account. The workflow updates only
   the application image. Review and install host file changes separately.
5. Record the currently running digest and verify a recent independent
   database backup. Use backward-compatible database changes. Image
   rollback cannot undo writes, schema changes or account configuration.

## Release and recovery

Run Pulse replay manually on main with confirmation deploy-protected-api.
Review both CI jobs and the image report before approving production.
The deploy job checks the saved image archive, publishes a unique tag
and pulls its registry digest on the host via IAP. It checks /health and
requires anonymous /api/reviews to return 401. Verify an authenticated
read and recent traffic after activation.

For a failed candidate the script switches back to the running image
captured before rollout. Exit 2 means recovery succeeded but deployment
failed. Exit 1 requires inspection. A first release has no fallback.
For manual recovery pull the previously recorded immutable reference and
run COMPOSE_PROJECT_NAME=pulse PULSE_MONITORING=1 bash scripts/rollout.sh
with that reference as the sole argument from /opt/pulse. If the existing
service fails its preflight, stop it first after preserving the database.
Follow the reliability runbook for storage failure.
