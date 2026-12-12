"""Pub/Sub pull consumer. Acknowledge only after SQLite commit."""

import json
import os
import sqlite3
import time
from contextlib import ExitStack, closing

from pulse.stream import connect, ingest


def consume(db, subscriber, subscription, messages, *, publisher=None, topic=None):
    if not messages:
        return
    if bool(topic) != (publisher is not None):
        raise ValueError("Configure both dead-letter topic and publisher")
    lines = [m.message.data for m in messages]
    rejected = []

    def collect(index, fingerprint, reason):
        rejected.append((index, fingerprint, reason))

    counts = ingest(db, "incident", lines, on_reject=collect)
    if topic:
        # Never acknowledge a failed publish. Redelivery may repeat a dead letter.
        pending = [
            publisher.publish(
                topic,
                lines[index],
                fingerprint=digest,
                reason=reason,
                source_subscription=subscription,
            )
            for index, digest, reason in rejected
        ]
        for future in pending:
            future.result(timeout=30)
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


def recover(operation, *, transient=(), sleep=time.sleep):
    """Retry a transient failure three times, then defer to process supervision."""
    for attempt in range(4):
        try:
            return operation()
        except (TimeoutError, ConnectionError, sqlite3.OperationalError, *transient) as error:
            if isinstance(error, sqlite3.OperationalError) and getattr(
                error, "sqlite_errorcode", 0
            ) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            if attempt == 3:
                raise
            delay = 2**attempt
            print(
                json.dumps(
                    {"severity": "WARNING", "retry_seconds": delay, "failure": type(error).__name__}
                ),
                flush=True,
            )
            sleep(delay)


def main():
    from google.api_core.exceptions import DeadlineExceeded, ServiceUnavailable, TooManyRequests
    from google.cloud import pubsub_v1

    subscription = os.environ["PULSE_SUBSCRIPTION"]
    with (
        ExitStack() as stack,
        closing(connect("data/generated/payments.sqlite")) as db,
        pubsub_v1.SubscriberClient() as sub,
    ):
        topic = os.environ.get("PULSE_DEAD_LETTER_TOPIC")
        publisher = pubsub_v1.PublisherClient() if topic else None
        if publisher is not None:
            stack.callback(publisher.stop)
        transient = (ServiceUnavailable, TooManyRequests, DeadlineExceeded)

        def pull():
            try:
                return sub.pull(
                    request={"subscription": subscription, "max_messages": 100},
                    timeout=30,
                    retry=None,
                ).received_messages
            except DeadlineExceeded:
                return []

        def process(batch):
            return consume(db, sub, subscription, batch, publisher=publisher, topic=topic)

        while True:
            messages = recover(pull, transient=transient)
            if messages:
                recover(lambda batch=messages: process(batch), transient=transient)


if __name__ == "__main__":
    main()
