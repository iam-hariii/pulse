#!/usr/bin/env bash
set -euo pipefail
export COMPOSE_PROJECT_NAME="pulse-ci-${GITHUB_RUN_ID:?}-${GITHUB_RUN_ATTEMPT:?}"
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
mkdir -p secrets
python -m pulse.access ci viewer secrets/accounts.json >/dev/null
trap 'docker compose -f compose.yaml -f compose.protected.yaml down -v' EXIT
bash scripts/rollout.sh pulse:local
before=$(docker compose ps -q api)
expected=$(docker inspect -f '{{.Image}}' "$before")
# Healthy HTTP server in demo mode must fail the protected endpoint probe.
docker build --pull=false -t pulse:unsafe-fixture - <<'DOCKER'
FROM pulse:local
CMD ["sh","-c","unset PULSE_ACCOUNTS_FILE; export PULSE_LOCAL_DEMO=1; exec gunicorn --bind=0.0.0.0:8765 'pulse.api:create_app()'"]
DOCKER
code=0
bash scripts/rollout.sh pulse:unsafe-fixture || code=$?
test "$code" -eq 2
actual=$(docker inspect -f '{{.Image}}' "$(docker compose ps -q api)")
test "$actual" = "$expected"
echo 'Original protected image restored'
