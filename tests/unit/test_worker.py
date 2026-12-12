from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pulse.stream import connect
from pulse.worker import consume


def test_redelivery(tmp_path):
    path = tmp_path / "test.db"
    db = connect(path)
    sub = Mock()
    messages = [SimpleNamespace(ack_id="a", message=SimpleNamespace(data=b"bad"))]
    sub.acknowledge.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        consume(db, sub, "s", messages)
    db.close()
    db = connect(path)
    assert db.execute("SELECT count(*) FROM rejects").fetchone() == (1,)
    sub.acknowledge.side_effect = None
    assert consume(db, sub, "s", messages)["rejected"] == 1
    assert db.execute("SELECT count(*) FROM rejects").fetchone() == (1,)
    sub.acknowledge.assert_called_with(request={"subscription": "s", "ack_ids": ["a"]})
    db.close()


def test_failed_write_is_unacked():
    sub = Mock()
    db = connect(":memory:")
    db.close()
    import sqlite3

    with pytest.raises(sqlite3.ProgrammingError):
        consume(db, sub, "s", [SimpleNamespace(message=SimpleNamespace(data=b"bad"))])
    sub.acknowledge.assert_not_called()


def sample():
    from pathlib import Path

    with Path("data/generated/incident.jsonl").open("rb") as f:
        return f.readline().strip()


def test_mixed_batch_publish_failure_and_retry():
    import hashlib

    db = connect(":memory:")
    sub, pub = Mock(), Mock()
    invalid = sample().replace(b"tenant-", b"tenant-\xff")
    messages = [
        SimpleNamespace(ack_id=str(i), message=SimpleNamespace(data=line))
        for i, line in enumerate([sample(), invalid])
    ]
    pub.publish.return_value.result.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        consume(db, sub, "s", messages, publisher=pub, topic="dead")
    sub.acknowledge.assert_not_called()
    pub.publish.assert_called_once_with(
        "dead",
        invalid,
        fingerprint=hashlib.sha256(invalid).hexdigest(),
        reason="invalid_event",
        source_subscription="s",
    )
    pub.publish.return_value.result.side_effect = None
    assert consume(db, sub, "s", messages, publisher=pub, topic="dead") == {
        "inserted": 0,
        "duplicates": 1,
        "rejected": 1,
    }
    sub.acknowledge.assert_called_once()
    db.close()


def test_replay_preflight_and_duplicate_filter():
    from pulse.replay import replay

    pub = Mock()
    line = sample()
    assert replay([line, line]) == {"validated": 1, "duplicates": 1, "published": 0}
    for bad in [b"bad", line.replace(b'"amount_minor":0', b'"amount_minor":1')]:
        with pytest.raises(ValueError, match="line 2"):
            replay([line, bad], publisher=pub, topic="source")
        pub.publish.assert_not_called()
    assert replay([line, line, b" " + line], publisher=pub, topic="source")["published"] == 1
    pub.publish.assert_called_once_with("source", line)


def test_recovery_limits():
    import sqlite3

    from pulse.worker import recover

    waits = []
    operation = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        recover(operation, sleep=waits.append)
    assert waits == [1, 2, 4]
    assert operation.call_count == 4
    operation = Mock(side_effect=sqlite3.OperationalError("bad schema"))
    with pytest.raises(sqlite3.OperationalError):
        recover(operation, sleep=waits.append)
    operation.assert_called_once()


def test_stream_recovers_from_locks_and_lost_acks(tmp_path):
    import sqlite3
    from contextlib import closing
    from itertools import islice
    from zipfile import ZipFile

    from pulse.worker import recover

    path = tmp_path / "stream.db"
    with closing(connect(path)) as db, closing(sqlite3.connect(path)) as lock:
        db.execute("PRAGMA busy_timeout=0")
        lock.execute("BEGIN IMMEDIATE")
        waits = []

        def release(delay):
            waits.append(delay)
            lock.rollback()

        subscriber = Mock()
        total = 0
        with (
            ZipFile("fixtures/sample.zip") as archive,
            archive.open("data/generated/incident.jsonl") as source,
        ):
            while lines := list(islice(source, 100)):
                batch = [
                    SimpleNamespace(ack_id=str(total + i), message=SimpleNamespace(data=line))
                    for i, line in enumerate(lines)
                ]
                lose_ack = total % 2000 == 0
                subscriber.acknowledge.side_effect = [TimeoutError(), None] if lose_ack else None
                result = recover(
                    lambda batch=batch: consume(db, subscriber, "test", batch), sleep=release
                )
                assert result["duplicates" if lose_ack else "inserted"] == len(lines)
                total += len(lines)
        assert total == 18980
        assert waits == [1, 2] + [1] * 9
        assert db.execute("select count(*) from events").fetchone() == (total,)
        assert db.execute("select count(*) from rejects").fetchone() == (0,)
