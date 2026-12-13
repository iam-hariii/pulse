"""Independent bucket check. Exit 0 healthy, 1 warning, 2 critical, 3 unknown."""

import argparse
import json
import os
import re
import subprocess
from datetime import UTC, datetime


def storage(*args):
    return subprocess.run(
        ["gcloud.cmd" if os.name == "nt" else "gcloud", "storage", *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    ).stdout


def check(bucket, run=storage, now=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Invalid bucket")
    prefix = f"gs://{bucket}/snapshots/"
    objects = set(run("ls", "--recursive", prefix).splitlines())
    pattern = re.compile(
        re.escape(prefix) + r"([0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]{6})-[a-f0-9]{32}/manifest\.json"
    )
    for uri in sorted(objects, reverse=True):
        match = pattern.fullmatch(uri)
        if not match:
            continue
        obj = uri.removesuffix("manifest.json") + "payments.sqlite"
        if obj not in objects:
            continue
        meta = json.loads(run("cat", uri))
        started = datetime.fromisoformat(meta["started_utc"])
        if (
            started.tzinfo is None
            or started.astimezone(UTC).strftime("%Y/%m/%d/%H%M%S") != match[1]
            or meta["object"] != obj
            or not re.fullmatch("[0-9a-f]{64}", meta["sha256"])
            or not {"events", "rejects", "reviews", "review_audit"} <= meta["rows"].keys()
        ):
            raise ValueError("Inconsistent backup metadata")
        age = int(((now or datetime.now(UTC)) - started).total_seconds() // 1)
        if age < 0:
            raise ValueError("Future backup")
        status = "critical" if age >= 3600 else "warning" if age >= 2700 else "healthy"
        return {"status": status, "age_seconds": age}
    return {"status": "critical", "reason": "no_complete_pair"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bucket")
    args = parser.parse_args()
    try:
        report = check(args.bucket)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, subprocess.SubprocessError):
        report = {"status": "unknown", "reason": "check_failed"}
    print(json.dumps({"event": "backup_freshness", **report}))
    return {"healthy": 0, "warning": 1, "critical": 2, "unknown": 3}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
