import json
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from scripts import backup_freshness as monitor

START = datetime(2026, 12, 31, 23, 45, tzinfo=UTC)
ROOT = "gs://pulse-test/snapshots/2026/12/31/234500-" + "a" * 32 + "/"
DATA = ROOT + "payments.sqlite"
META = ROOT + "manifest.json"


def fake(objects=(DATA, META), **changes):
    record = {
        "object": DATA,
        "started_utc": START.isoformat(),
        "sha256": "b" * 64,
        "rows": dict.fromkeys(["events", "rejects", "reviews", "review_audit"], 0),
        **changes,
    }

    def run(*args):
        if args == ("ls", "--recursive", "gs://pulse-test/snapshots/"):
            return "\n".join(objects)
        assert args == ("cat", META)
        return json.dumps(record)

    return run


@pytest.mark.parametrize(
    "seconds,status", [(2699, "healthy"), (2700, "warning"), (3599, "warning"), (3600, "critical")]
)
def test_age_across_year_boundary(seconds, status):
    now = START + timedelta(seconds=seconds)
    assert monitor.check("pulse-test", fake(), now) == {"status": status, "age_seconds": seconds}


@pytest.mark.parametrize("objects", [[], [DATA], [META], [DATA, META.replace("pulse-test", "other")]])
def test_incomplete(objects):
    assert monitor.check("pulse-test", fake(objects), START)["status"] == "critical"


@pytest.mark.parametrize(
    "changes", [{"object": "wrong"}, {"sha256": "bad"}, {"rows": {}}, {"started_utc": "bad"}]
)
def test_mismatch(changes):
    with pytest.raises(ValueError):
        monitor.check("pulse-test", fake(**changes), START)


def test_clock_skew():
    with pytest.raises(ValueError):
        monitor.check("pulse-test", fake(), START - timedelta(milliseconds=1))


def test_newer_orphan_does_not_hide_stale_pair():
    orphan = DATA.replace("2026/12/31/234500", "2027/01/01/004500")
    result = monitor.check("pulse-test", fake([DATA, META, orphan]), START + timedelta(hours=1))
    assert result["status"] == "critical"


def test_unavailable(monkeypatch, capsys):
    def fail(bucket):
        raise subprocess.TimeoutExpired("private", 90)

    monkeypatch.setattr(monitor, "check", fail)
    monkeypatch.setattr("sys.argv", ["monitor", "pulse-test"])
    assert monitor.main() == 3
    output = capsys.readouterr().out
    assert "private" not in output
    assert json.loads(output)["status"] == "unknown"
