"""Create an online snapshot and publish its completion manifest last."""

import argparse
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from scripts.recovery import snapshot


def upload(file, uri):
    subprocess.run(
        ["gcloud", "storage", "cp", "--quiet", "--if-generation-match=0", str(file), uri],
        check=True,
        timeout=600,
    )


def publish(source, bucket, send=upload):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Provide the backup bucket name only")
    now = datetime.now(UTC)
    prefix = f"gs://{bucket}/snapshots/{now:%Y/%m/%d/%H%M%S}-{uuid4().hex}"
    with TemporaryDirectory() as temp:
        data = Path(temp) / "payments.sqlite"
        meta = Path(temp) / "manifest.json"
        info = snapshot(source, data)
        if not {"reviews", "review_audit"} <= info["rows"].keys():
            raise ValueError("Expected a review database")
        info.update(started_utc=now.isoformat(), object=prefix + "/payments.sqlite")
        meta.write_text(json.dumps(info, sort_keys=True), encoding="utf8")
        send(data, info["object"])
        send(meta, prefix + "/manifest.json")
        return {
            "event": "backup_complete",
            "manifest": prefix + "/manifest.json",
            "sha256": info["sha256"],
            "started_utc": info["started_utc"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("bucket")
    args = parser.parse_args()
    print(json.dumps(publish(args.database, args.bucket)))


if __name__ == "__main__":
    main()
