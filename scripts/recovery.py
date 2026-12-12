"""Online SQLite backup and verified restore to a fresh destination only."""

import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"events", "rejects"} <= tables:
        raise ValueError("Missing Pulse tables")
    return {
        name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        for name in ("events", "rejects", "reviews", "review_audit")
        if name in tables
    }


def snapshot(source, target, expected=None):
    started = monotonic()
    if any(Path(str(target) + ext).exists() for ext in ("", "-wal", "-shm", "-journal")):
        raise FileExistsError(target)
    if expected is not None and (
        digest(source) != expected
        or any(Path(str(source) + ext).exists() for ext in ("-wal", "-journal"))
    ):
        raise ValueError("Expected a standalone backup with matching SHA-256")

    def progress(status, remaining, total):
        if monotonic() - started > 120:
            raise TimeoutError("SQLite copy exceeded 120 seconds")

    with TemporaryDirectory(dir=target.parent) as scratch:
        path = Path(scratch) / "copy.sqlite"
        with (
            closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db,
            closing(sqlite3.connect(path)) as out,
        ):
            db.backup(out, pages=256, progress=progress)
            out.execute("PRAGMA journal_mode=DELETE")
            counts = check(out)
        if expected is not None and digest(source) != expected:
            raise ValueError("Backup changed during restore")
        checksum = digest(path)
        os.link(path, target)
    return {"rows": counts, "sha256": checksum, "seconds": round(monotonic() - started, 3)}


def drill(source):
    with TemporaryDirectory() as scratch:
        backup = Path(scratch) / "snapshot.sqlite"
        restored = Path(scratch) / "restored.sqlite"
        saved = snapshot(source, backup)
        result = snapshot(backup, restored, saved["sha256"])

        def contents(file):
            with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
                h = hashlib.sha256()
                for line in db.iterdump():
                    h.update(line.encode() + b"\n")
                return h.digest()

        if saved["rows"] != result["rows"] or contents(backup) != contents(restored):
            raise ValueError("Restored data differs")
        return {"verified": True, "backup": saved, "restore": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("backup", "restore", "drill"):
        command = commands.add_parser(name)
        command.add_argument("source", type=Path)
        if name != "drill":
            command.add_argument("target", type=Path)
        if name == "restore":
            command.add_argument("--sha256", required=True)
    args = parser.parse_args()
    result = (
        drill(args.source)
        if args.command == "drill"
        else snapshot(args.source, args.target, getattr(args, "sha256", None))
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
