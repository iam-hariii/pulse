"""Bounded, local-only load tests using the packaged synthetic payment fixture."""

import argparse
import base64
import hashlib
import json
import math
import os
import platform
import secrets
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from time import perf_counter
from uuid import UUID
from wsgiref.simple_server import WSGIServer, make_server
from zipfile import ZipFile

from pulse.access import Account
from pulse.api import application
from pulse.stream import connect, exposure, ingest
from scripts.evaluate_ai import sample


def latency(values):
    ordered = sorted(values)
    return (
        {
            f"p{p}_ms": round(1000 * ordered[math.ceil(len(ordered) * p / 100) - 1], 2)
            for p in (50, 95, 99, 100)
        }
        if values
        else {}
    )


def rows(count):
    with ZipFile("fixtures/sample.zip") as archive:
        lines = archive.read("data/generated/incident.jsonl").splitlines()
    for i in range(count):
        line = lines[i % len(lines)]
        old = json.loads(line)["event_id"]
        yield line.replace(old.encode(), str(UUID(int=i + 1)).encode(), 1)


def stream(path, count):
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        events = list(rows(count))
        phases = {}
        for expected in ("inserted", "duplicates"):
            totals = Counter()
            timings = []
            start = perf_counter()
            for pos in range(0, count, 100):
                tick = perf_counter()
                totals.update(ingest(db, "incident", events[pos : pos + 100]))
                timings.append(perf_counter() - tick)
            elapsed = perf_counter() - start
            if totals[expected] != count:
                raise RuntimeError(totals)
            phases[expected] = {
                "events": count,
                "seconds": round(elapsed, 3),
                "events_per_second": round(count / elapsed),
                **latency(timings),
            }
        if db.execute("select count(*) from events").fetchone()[0] != count:
            raise RuntimeError("Unexpected persisted count")
        return phases, exposure(db)


class Server(WSGIServer):
    request_queue_size = 64


def load(port, clients, repeats, expected, token):
    barrier = Barrier(clients + 1, timeout=30)

    def client(i):
        auth = base64.b64encode(f"user{i}:{token}".encode()).decode()
        records = []
        barrier.wait()
        for _ in range(repeats):
            start = perf_counter()
            try:
                with closing(HTTPConnection("127.0.0.1", port, timeout=15)) as http:
                    http.request("GET", "/api/windows", headers={"Authorization": "Basic " + auth})
                    response = http.getresponse()
                    body = response.read()
                    elapsed = perf_counter() - start
                    if response.status != 200:
                        records.append(str(response.status))
                    elif hashlib.sha256(body).digest() != expected:
                        records.append("content_mismatch")
                    else:
                        records.append(elapsed)
            except (HTTPException, OSError) as error:
                records.append(type(error).__name__)
        return records

    with ThreadPoolExecutor(max_workers=clients) as pool:
        futures = [pool.submit(client, i) for i in range(clients)]
        start = perf_counter()
        barrier.wait()
        results = [v for future in futures for v in future.result()]
        duration = perf_counter() - start
    good = [v for v in results if isinstance(v, float)]
    return {
        "clients": clients,
        "requests": len(results),
        "errors": dict(Counter(v for v in results if isinstance(v, str))),
        "successes": len(good),
        "successes_per_second": round(len(good) / duration, 2),
        "within_one_second": sum(v <= 1 for v in good),
        **latency(good),
    }


def run(path, count, repeats):
    phases, windows = stream(path, count)
    expected = hashlib.sha256(json.dumps(windows).encode()).digest()
    token = secrets.token_urlsafe(32)
    levels = (1, 4, 8, 16)
    users = {
        f"user{i}": Account(role="viewer", digest=hashlib.sha256(token.encode()).hexdigest())
        for i in range(max(levels))
    }

    contexts = sample()

    with make_server("127.0.0.1", 0, None, server_class=Server) as server:

        def serve():
            with closing(connect(path)) as db:
                server.set_app(application(db, contexts, b"", users=users))
                server.serve_forever(poll_interval=0.05)

        thread = Thread(target=serve, daemon=True)
        thread.start()
        try:
            cold = load(server.server_port, 1, 1, expected, token)
            measurements = [load(server.server_port, n, repeats, expected, token) for n in levels]
        finally:
            server.shutdown()
            thread.join()
    with closing(connect(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("Integrity check failed")
    return {
        "platform": platform.system(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "ingestion": phases,
        "windows": len(windows),
        "cold": cold,
        "load": measurements,
        "integrity": "ok",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=100000)
    parser.add_argument("--repeats", type=int, default=12)
    args = parser.parse_args()
    if not 100 <= args.events <= 1000000 or not 1 <= args.repeats <= 29:
        parser.error("Use 100 to 1000000 events and 1 to 29 repeats")
    with TemporaryDirectory() as scratch, open(os.devnull, "w") as sink, redirect_stderr(sink):
        os.environ.pop("PULSE_LOG_FILE", None)
        report = run(Path(scratch) / "load.sqlite", args.events, args.repeats)
    print(json.dumps(report, indent=2))
    if any(row["errors"] for row in [report["cold"], *report["load"]]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
