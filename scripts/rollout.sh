#!/usr/bin/env bash
# Run on the private host from the release checkout with the protected overlay.
set -euo pipefail
: "${COMPOSE_PROJECT_NAME:?Set the existing Compose project name}"
: "${1:?Pass a locally available candidate image}"
compose=(docker compose -f compose.yaml -f compose.protected.yaml -f compose.release.yaml)
if [[ "${PULSE_MONITORING:-0}" == 1 ]]; then compose+=(-f compose.monitoring.yaml); fi
export PULSE_RELEASE="$1"
docker image inspect "$1" >/dev/null
"${compose[@]}" config -q
current=$("${compose[@]}" ps -q api)
worker=$("${compose[@]}" --profile stream ps -aq worker)
if [[ -n "$worker" ]]; then
  echo "This rollout supports API-only projects. Coordinate streaming releases separately." >&2
  exit 1
fi

probe() {
  "${compose[@]}" exec -T api python - <<'PY'
from urllib.error import HTTPError
from urllib.request import urlopen
import json
base="http://127.0.0.1:8765"
with urlopen(base+"/health",timeout=5) as response:
    if json.load(response).get("status") != "ok": raise RuntimeError("Unhealthy API")
try:
    urlopen(base+"/api/reviews",timeout=5)
except HTTPError as error:
    if error.code != 401: raise
else:
    raise RuntimeError("Protected endpoint allowed anonymous access")
PY
}

activate() {
  export PULSE_RELEASE="$1"
  "${compose[@]}" up --no-build --pull never --wait --wait-timeout 100 -d api && probe
}

if [[ -n "$current" ]]; then
  probe
  original=$(docker inspect --format '{{.Image}}' "$current")
  previous="pulse-rollback:${COMPOSE_PROJECT_NAME}"
  docker tag "$original" "$previous"
fi

if activate "$1"; then
  echo "Protected release verified"
  exit 0
fi
if [[ -z "$current" ]]; then
  "${compose[@]}" stop api
  echo "First rollout failed. No previous release exists." >&2
  exit 1
fi
echo "Candidate failed. Restoring previous image." >&2
activate "$previous" || { "${compose[@]}" stop api; echo "Rollback failed. Manual recovery required." >&2; exit 1; }
echo "Rollback verified" >&2
exit 2
