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
    file = tmp_path / "example"
    file.write_bytes(b"abc")
    with (
        patch("scripts.offsite.subprocess.run") as run,
        patch("scripts.offsite.HTTPSConnection") as make,
    ):
        run.return_value.stdout = "temporary-test-value"
        client = make.return_value
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"name":"a/b","size":"3"}'
        upload(file, "gs://pulse-private-backups/a/b")
        make.assert_called_once_with("storage.googleapis.com", timeout=600)
        assert client.request.call_count == 1
        method, path, _, headers = client.request.call_args.args
        assert method == "POST"
        assert "ifGenerationMatch=0" in path and "name=a%2Fb" in path
        assert headers["Content-Length"] == "3"
        response.status = 412
        with pytest.raises(OSError, match="412"):
            upload(file, "gs://pulse-private-backups/a/b")
        response.status = 200
        response.read.return_value = b'{"name":"a/b","size":"4"}'
        with pytest.raises(ValueError, match="receipt"):
            upload(file, "gs://pulse-private-backups/a/b")
