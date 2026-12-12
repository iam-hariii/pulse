"""Pub/Sub pull consumer. Acknowledge only after SQLite commit."""

import json
import os
from contextlib import closing

from pulse.stream import connect, ingest


def consume(db, subscriber, subscription, messages):
    if not messages:
        return
    lines = [m.message.data.decode("utf8", errors="replace") for m in messages]
    counts = ingest(db, "incident", lines)
    print(
        json.dumps({"severity": "WARNING" if counts["rejected"] else "INFO", **counts}), flush=True
    )
    subscriber.acknowledge(
        request={
            "subscription": subscription,
            "ack_ids": [m.ack_id for m in messages],
        }
    )
    return counts


def main():
    from google.api_core.exceptions import DeadlineExceeded
    from google.cloud import pubsub_v1

    subscription = os.environ["PULSE_SUBSCRIPTION"]
    with (
        closing(connect("data/generated/payments.sqlite")) as db,
        pubsub_v1.SubscriberClient() as sub,
    ):
        while True:
            try:
                result = sub.pull(
                    request={"subscription": subscription, "max_messages": 100}, timeout=30
                )
            except DeadlineExceeded:
                continue
            consume(db, sub, subscription, result.received_messages)


if __name__ == "__main__":
    main()
