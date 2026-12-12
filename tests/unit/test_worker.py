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
