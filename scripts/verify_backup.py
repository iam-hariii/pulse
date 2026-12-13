"""Time an isolated restore using a trusted backup_complete receipt."""

import argparse
import json
import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from scripts.recovery import snapshot


def download(uri, target):
    subprocess.run(
        [
            "gcloud.cmd" if os.name == "nt" else "gcloud",
            "storage",
            "cp",
            "--quiet",
            uri,
            str(target),
        ],
        check=True,
        timeout=600,
    )


def verify(receipt, bucket, fetch=download):
    start = monotonic()
    uri = receipt["manifest"]
    checksum = receipt["sha256"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Invalid bucket")
    prefix = f"gs://{bucket}/snapshots/"
    pattern = r"[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]{6}-[a-f0-9]{32}/manifest\.json"
    if not uri.startswith(prefix) or not re.fullmatch(pattern, uri[len(prefix) :]):
        raise ValueError("Unexpected manifest location")
    if receipt["event"] != "backup_complete" or not re.fullmatch("[a-f0-9]{64}", checksum):
        raise ValueError("Invalid receipt")
    started = datetime.fromisoformat(receipt["started_utc"])
    age = (datetime.now(UTC) - started).total_seconds()
    if age < 0:
        raise ValueError("Future snapshot")
    with TemporaryDirectory() as temp:
        root = Path(temp)
        meta = root / "manifest.json"
        fetch(uri, meta)
        manifest = json.loads(meta.read_text(encoding="utf8"))
        obj = uri.removesuffix("manifest.json") + "payments.sqlite"
        if (
            manifest["object"] != obj
            or manifest["sha256"] != checksum
            or manifest["started_utc"] != receipt["started_utc"]
        ):
            raise ValueError("Manifest differs from receipt")
        data = root / "payments.sqlite"
        fetch(obj, data)
        restored = snapshot(data, root / "restored.sqlite", checksum)
        rows = restored["rows"]
        if rows != manifest["rows"] or not {"reviews", "review_audit"} <= rows.keys():
            raise ValueError("Unexpected restored tables or row counts")
    return {
        "event": "restore_verified",
        "sha256": checksum,
        "rows": rows,
        "snapshot_age_seconds": round(age, 3),
        "elapsed_seconds": round(monotonic() - start, 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("bucket")
    args = parser.parse_args()
    print(json.dumps(verify(json.loads(args.receipt.read_text(encoding="utf8")), args.bucket)))
