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
