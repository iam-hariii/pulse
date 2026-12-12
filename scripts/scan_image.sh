#!/usr/bin/env bash
set -euo pipefail
dir=$(mktemp -d)
url=https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz
curl -fsSL --retry 3 "$url" -o "$dir/trivy.tar.gz"
echo "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6  $dir/trivy.tar.gz" | sha256sum -c -
tar -xzf "$dir/trivy.tar.gz" -C "$dir" trivy
"$dir/trivy" fs --scanners secret --quiet --exit-code 1 --format json --output "$dir/secrets.json" .
"$dir/trivy" image --image-src docker --scanners vuln --list-all-pkgs --severity HIGH,CRITICAL --format json --output trivy.json pulse:local
python - <<'PY'
import json
import os
from pathlib import Path

report = json.loads(Path('trivy.json').read_text())
if not {"os-pkgs", "lang-pkgs"} <= {r.get("Class") for r in report.get("Results", []) if r.get("Packages")}:
    raise SystemExit("Missing scan results")
blocking = 0
findings = 0
ids = set()
for target in report["Results"]:
    for item in target.get("Vulnerabilities", []):
        findings += 1
        ids.add(item["VulnerabilityID"])
        fixed = item.get("FixedVersion")
        print(item["Severity"], item["VulnerabilityID"], item["PkgName"], fixed or "no fix")
        blocking += 1
summary = f"{findings} high or critical package findings across {len(ids)} unique IDs. {blocking} blocking high or critical findings."
print(summary)
if os.getenv("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as output:
        print("### Image review\n",summary,file=output)
        if findings:
            print("Review the image-vulnerabilities artifact before release.",file=output)
if blocking:
    raise SystemExit(f"{blocking} blocking high or critical findings")
PY
