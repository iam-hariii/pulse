import json
from contextlib import closing
from pathlib import Path

import pytest

from pulse.stream import connect
from scripts.export_windows import export


def test_snapshot(tmp_path):
    database = tmp_path / "test.sqlite"
    target = tmp_path / "sample.jsonl"
    with closing(connect(database)) as db:
        for stream, kind in [("baseline", "payment_success"), ("incident", "payment_failed")]:
            db.execute(
                "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    stream,
                    "example",
                    "private",
                    "secret",
                    "2026-01-01T10:00Z",
                    "IN",
                    "INR",
                    kind,
                    100,
                ),
            )
        db.commit()
    assert export(database, target) == 2
    schema = json.loads(Path("warehouse/schemas/payment_windows.json").read_text())
    required = {f["name"] for f in schema if f["mode"] == "REQUIRED"}
    fields = {f["name"] for f in schema}
    rows = [json.loads(line) for line in target.read_text().splitlines()]
    for row in rows:
        assert required <= set(row) <= fields
        assert row["hour"] == "2026-01-01 10:00:00"
    assert rows[1]["scenario_minor"] == 25
    assert "private" not in target.read_text()
    with pytest.raises(FileExistsError):
        export(database, target)
