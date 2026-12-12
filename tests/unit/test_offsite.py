import json
import shutil
from contextlib import closing
from unittest.mock import Mock, patch

import pytest

from pulse.api import application
from pulse.stream import connect
from scripts.offsite import publish, upload
from scripts.recovery import snapshot


def test_offsite(tmp_path):
    source = tmp_path / "source.sqlite"
    store = tmp_path / "object-store"
    store.mkdir()
    sent = []

    def copy(file, uri):
        assert uri.startswith("gs://pulse-private-backups/snapshots/")
        sent.append(uri)
        shutil.copyfile(file, store / file.name)

    with closing(connect(source)) as db:
        application(db, [], b"")
        with db:
            db.execute("INSERT INTO reviews VALUES('v','test',0,'sample note')")
        receipt = publish(source, "pulse-private-backups", copy)
    assert "sample note" not in json.dumps(receipt)
    manifest = json.loads((store / "manifest.json").read_text())
    assert sent == [manifest["object"], receipt["manifest"]]
    assert receipt["sha256"] == manifest["sha256"]
    restored = tmp_path / "fresh.sqlite"
    snapshot(store / "payments.sqlite", restored, receipt["sha256"])
    with closing(connect(restored)) as db:
        assert db.execute("SELECT body FROM reviews").fetchall() == [("sample note",)]
    broken = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        publish(source, "pulse-private-backups", broken)
    assert broken.call_count == 1
    assert not broken.call_args.args[0].exists()
    with pytest.raises(ValueError):
        publish(source, "gs://wrong/path", broken)


def test_precondition(tmp_path):
    with patch("scripts.offsite.subprocess.run") as run:
        upload(tmp_path / "test", "gs://pulse-private-backups/snapshot")
    assert "--if-generation-match=0" in run.call_args.args[0]
    assert run.call_args.kwargs["check"] is True
