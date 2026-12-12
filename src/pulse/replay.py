"""Preflight corrected JSONL, then optionally publish to the original topic."""

import argparse
import json
from contextlib import closing
from pathlib import Path

from pulse.stream import connect, ingest


def replay(lines, *, topic=None, publisher=None):
    if bool(topic) != (publisher is not None):
        raise ValueError("Specify both destination and publisher")
    unique = []
    errors = []

    def reject(index, digest, reason):
        errors.append(f"line {index + 1} ({reason})")

    def records():
        seen = set()
        for raw in lines:
            line = raw.rstrip(b"\r\n")
            if line not in seen:
                seen.add(line)
                unique.append(line)
            yield line

    with closing(connect(":memory:")) as db:
        counts = ingest(db, "incident", records(), on_reject=reject)
    if errors:
        raise ValueError("Replay blocked at " + ", ".join(errors[:10]))
    # Byte-identical repeats are skipped. Equivalent JSON also shares an event ID.
    sent = 0
    if publisher is not None:
        identities = set()
        from pulse.common.events import BusinessEvent

        for line in unique:
            event = BusinessEvent.model_validate_json(line)
            key = (event.tenant_id, event.event_id)
            if key not in identities:
                publisher.publish(topic, line).result(timeout=30)
                identities.add(key)
                sent += 1
    return {"validated": counts["inserted"], "duplicates": counts["duplicates"], "published": sent}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--publish-to", help="Full Pub/Sub source topic name. Default is dry run.")
    args = parser.parse_args()
    with args.file.open("rb") as lines:
        if args.publish_to:
            from google.cloud import pubsub_v1

            publisher = pubsub_v1.PublisherClient()
            try:
                report = replay(lines, topic=args.publish_to, publisher=publisher)
            finally:
                publisher.stop()
        else:
            report = replay(lines)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
