import json
import sqlite3
from contextlib import closing

import pytest

from pulse.operations import instrument
from pulse.stream import connect
from scripts.recovery import drill, snapshot
from scripts.service_levels import summarize


def test_online_copy(tmp_path):
    source = tmp_path / "db"
    backup = tmp_path / "backup"
    target = tmp_path / "restore"
    with closing(connect(source)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
        CREATE TABLE reviews(body TEXT);
        CREATE TABLE review_audit(actor TEXT);
        INSERT INTO reviews VALUES('approved');
        INSERT INTO review_audit VALUES('reviewer');
        """)
        db.execute("INSERT INTO reviews VALUES ('uncommitted')")
        result = snapshot(source, backup)
        assert result["rows"]["reviews"] == 1
        assert drill(source)["verified"]
        db.rollback()
    with pytest.raises(FileExistsError):
        snapshot(backup, source, result["sha256"])
    with pytest.raises(ValueError):
        snapshot(backup, target, "0" * 64)
    assert not target.exists()
    snapshot(backup, target, result["sha256"])
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("SELECT body FROM reviews").fetchall() == [("approved",)]
        assert db.execute("SELECT actor FROM review_audit").fetchall() == [("reviewer",)]


def test_signals(capsys, monkeypatch):
    monkeypatch.setenv("PULSE_ENVIRONMENT", "test")

    def fail(env, start):
        raise ValueError("sensitive")

    with pytest.raises(ValueError):
        instrument(fail)({"PATH_INFO": "/private", "HTTP_AUTHORIZATION": "secret"}, None)
    text = capsys.readouterr().err
    assert all(term not in text for term in ("private", "secret", "sensitive"))
    row = json.loads(text)
    assert row["status"] == 500
    lines = [text] + [
        json.dumps({**row, "status": status, "duration_ms": duration})
        for status, duration in [(401, 0), (200, 1000), (200, 1001)]
    ]
    summary = summarize(lines, "test")
    assert summary["availability"] == 2 / 3
    assert summary["within_one_second"] == 0.5
    assert summarize(lines, "other")["availability_target_met"] is None
