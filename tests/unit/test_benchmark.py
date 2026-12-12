import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from unittest.mock import patch

from pulse.api import application
from pulse.stream import connect, exposure
from scripts.benchmark import latency


def windows(app):
    response = []
    body = app(
        {"REQUEST_METHOD": "GET", "PATH_INFO": "/api/windows"},
        lambda code, headers: response.extend([code, dict(headers)]),
    )
    assert response[0].startswith("200")
    assert response[1]["Content-Type"] == "application/json"
    return json.loads(body[0])


def insert(db, i):
    db.execute(
        "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)",
        (
            "incident",
            "tenant",
            str(i),
            "hash",
            "2026-12-01T10:00Z",
            "IN",
            "INR",
            "payment_failed",
            100,
        ),
    )


def test_cache_revision(tmp_path):
    path = tmp_path / "pulse.sqlite"
    with closing(connect(path)) as db, closing(connect(path)) as worker:
        app = application(db, [], b"page")
        with patch("pulse.api.exposure", wraps=exposure) as query:
            assert windows(app) == windows(app) == []
            assert query.call_count == 1
            with db:
                insert(db, 1)
            assert windows(app)[0]["attempts"] == 1
            insert(worker, 2)
            assert windows(app)[0]["attempts"] == 1
            worker.commit()
            assert windows(app)[0]["attempts"] == 2
            assert query.call_count == 3
            insert(db, 3)
            assert windows(app)[0]["attempts"] == 3
            db.rollback()
            assert windows(app)[0]["attempts"] == 2


def test_concurrent_wal_reads(tmp_path):
    path = tmp_path / "stress.sqlite"
    barrier = Barrier(2, timeout=30)
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        app = application(db, [], b"page")

        def write():
            with closing(sqlite3.connect(path)) as worker:
                for start in range(0, 10000, 100):
                    with worker:
                        for i in range(start, start + 100):
                            insert(worker, i)
                        barrier.wait()
                        barrier.wait()

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(write)
            for expected in range(0, 10000, 100):
                barrier.wait()
                try:
                    row = windows(app)
                    assert (row[0]["attempts"] if row else 0) == expected
                finally:
                    barrier.wait()
            future.result()
        assert windows(app)[0]["failed_minor"] == 1000000


def test_latency():
    assert latency([0.02, 0.01])["p50_ms"] == 10
    assert latency([i / 1000 for i in range(1, 101)])["p95_ms"] == 95
    assert latency([]) == {}
