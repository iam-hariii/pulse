"""Explicit live smoke test using temporary Pub/Sub resources and synthetic data."""

import argparse
import hashlib
import sys
from contextlib import ExitStack, closing
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile

from google.api_core.exceptions import DeadlineExceeded, NotFound
from google.cloud import pubsub_v1
from google.oauth2.credentials import Credentials

from pulse.replay import replay
from pulse.stream import connect
from pulse.worker import consume


def pull(sub, name, count):
    deadline = monotonic() + 75
    messages = []
    while len(messages) < count and monotonic() < deadline:
        try:
            batch = sub.pull(
                request={"subscription": name, "max_messages": count - len(messages)},
                retry=None,
                timeout=10,
            )
            messages.extend(batch.received_messages)
        except DeadlineExceeded:
            continue
    if len(messages) != count:
        raise TimeoutError(f"Received {len(messages)} of {count} messages")
    return messages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--token-stdin", action="store_true")
    args = parser.parse_args()
    credentials = None
    if args.token_stdin:
        token = sys.stdin.readline().strip()
        if not token:
            raise RuntimeError("Missing access token")
        credentials = Credentials(token)
    prefix = "pulse-check-" + uuid4().hex[:16]
    print(prefix, flush=True)
    pub = pubsub_v1.PublisherClient(credentials=credentials)
    with (
        pubsub_v1.SubscriberClient(credentials=credentials) as sub,
        closing(connect(":memory:")) as db,
    ):
        topics, subs = [], []
        with ExitStack() as cleanup:
            for suffix in ("source", "dead"):
                name = prefix + "-" + suffix
                topic = pub.topic_path(args.project, name)
                subscription = sub.subscription_path(args.project, name)
                pub.create_topic(request={"name": topic}, timeout=20)
                cleanup.callback(pub.delete_topic, request={"topic": topic}, timeout=20)
                topics.append(topic)
                sub.create_subscription(
                    request={"name": subscription, "topic": topic, "ack_deadline_seconds": 120},
                    timeout=20,
                )
                cleanup.callback(
                    sub.delete_subscription, request={"subscription": subscription}, timeout=20
                )
                subs.append(subscription)
            with (
                ZipFile("fixtures/sample.zip") as archive,
                archive.open("data/generated/incident.jsonl") as f,
            ):
                good, corrected = f.readline().strip(), f.readline().strip()
            bad = b"malformed-synthetic-probe"
            for data in (good, good, bad):
                pub.publish(topics[0], data).result(timeout=30)
            result = consume(
                db, sub, subs[0], pull(sub, subs[0], 3), publisher=pub, topic=topics[1]
            )
            print(result, flush=True)
            assert result == {"inserted": 1, "duplicates": 1, "rejected": 1}
            dead = pull(sub, subs[1], 1)[0]
            assert dead.message.data == bad
            assert dead.message.attributes["fingerprint"] == hashlib.sha256(bad).hexdigest()
            assert dead.message.attributes["reason"] == "invalid_event"
            replay([corrected], topic=topics[0], publisher=pub)
            result = consume(
                db, sub, subs[0], pull(sub, subs[0], 1), publisher=pub, topic=topics[1]
            )
            assert result["inserted"] == 1
            sub.acknowledge(request={"subscription": subs[1], "ack_ids": [dead.ack_id]})
            print("Replay verified", flush=True)
        for getter, kind, names in [
            (pub.get_topic, "topic", topics),
            (sub.get_subscription, "subscription", subs),
        ]:
            for name in names:
                try:
                    getter(request={kind: name}, timeout=20)
                except NotFound:
                    continue
                raise RuntimeError(f"Cleanup incomplete for {name}")
        print("Verified removal of both topics and both subscriptions")


if __name__ == "__main__":
    main()
