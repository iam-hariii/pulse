"""Create an online snapshot and publish its completion manifest last."""

import argparse
import json
import os
import re
import subprocess
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from uuid import uuid4

from scripts.recovery import snapshot


def upload(file, uri):
    """Create without an object metadata lookup or overwrite permission."""
    match = re.fullmatch(r"gs://([a-z0-9][a-z0-9-]{1,61}[a-z0-9])/(.+)", uri)
    if not match:
        raise ValueError("Invalid storage destination")
    bucket, name = match.groups()
    token = subprocess.run(
        ["gcloud.cmd" if os.name == "nt" else "gcloud", "auth", "print-access-token", "--quiet"],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()
    query = urlencode({"uploadType": "media", "ifGenerationMatch": 0, "name": name})
    with closing(HTTPSConnection("storage.googleapis.com", timeout=600)) as client:
        with file.open("rb") as stream:
            client.request(
                "POST",
                f"/upload/storage/v1/b/{bucket}/o?{query}",
                stream,
                {
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(file.stat().st_size),
                },
            )
        response = client.getresponse()
        if response.status != 200:
            raise OSError(f"Storage upload failed with status {response.status}")
        info = json.loads(response.read())
        if info["name"] != name or int(info["size"]) != file.stat().st_size:
            raise ValueError("Unexpected upload receipt")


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
