import json
from contextlib import closing
from unittest.mock import Mock

import pytest

from pulse.api import application
from pulse.stream import connect
from scripts.offsite import publish
from scripts.verify_backup import download, verify


@pytest.fixture
def backup(tmp_path):
    source = tmp_path / "live.sqlite"
    objects = {}
    with closing(connect(source)) as db:
        application(db, [], b"")
        with db:
            db.execute("INSERT INTO reviews VALUES('v','test',0,'private note')")
        receipt = publish(source, "pulse-test", lambda f, uri: objects.update({uri: f.read_bytes()}))
    return receipt, objects


def test_restore(backup):
    receipt, objects = backup
    paths = []

    def fetch(uri, dest):
        paths.append(dest)
        dest.write_bytes(objects[uri])

    report = verify(receipt, "pulse-test", fetch)
    assert report["rows"]["reviews"] == 1
    assert report["elapsed_seconds"] >= 0
    assert report["snapshot_age_seconds"] >= 0
    assert "private note" not in json.dumps(report)
    assert len(paths) == 2 and not paths[0].parent.exists()


@pytest.mark.parametrize("field", ["object", "sha256", "started_utc", "rows", "data"])
def test_corruption(backup, field):
    receipt, objects = backup
    key = receipt["manifest"]
    manifest = json.loads(objects[key])
    if field == "data":
        objects[manifest["object"]] += b"changed"
    else:
        manifest[field] = "changed"
        objects[key] = json.dumps(manifest).encode()
    with pytest.raises(ValueError):
        verify(receipt, "pulse-test", lambda uri, dest: dest.write_bytes(objects[uri]))


@pytest.mark.parametrize("bucket", ["another-bucket", "../bad", "a*"])
def test_wrong_bucket(backup, bucket):
    fetch = Mock()
    with pytest.raises(ValueError):
        verify(backup[0], bucket, fetch)
    fetch.assert_not_called()


def test_failed_download(monkeypatch, tmp_path):
    run = Mock(side_effect=TimeoutError)
    monkeypatch.setattr("scripts.verify_backup.subprocess.run", run)
    with pytest.raises(TimeoutError):
        download("gs://pulse-test/object", tmp_path / "file")
    assert run.call_args.kwargs == {"timeout": 600, "check": True}
