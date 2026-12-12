"""Sustained authenticated loopback traffic against a disposable Pulse database."""

import base64
import hashlib
import json
import secrets
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter, sleep
from wsgiref.simple_server import WSGIRequestHandler, make_server

from pulse.access import Account
from pulse.api import application
from pulse.stream import connect, exposure
from scripts.benchmark import latency, rows, stream
from scripts.evaluate_ai import sample
from scripts.recovery import drill


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def exercise(path, rounds=120, seed=10000, interval=1):
    stream(path, seed)
    events = iter(rows(seed + rounds))
    for _ in range(seed):
        next(events)
    token = secrets.token_urlsafe(32)
    users = {
        f"user{i}": Account(
            role="producer" if i == 0 else "viewer",
            digest=hashlib.sha256(token.encode()).hexdigest(),
        )
        for i in range(5)
    }

    def request(i, body=None):
        auth = base64.b64encode(f"user{i}:{token}".encode()).decode()
        headers = {
            "Authorization": "Basic " + auth,
            "Content-Type": "application/json",
            "X-Pulse": "local",
        }
        start = perf_counter()
        with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=10)) as conn:
            conn.request(
                "GET" if i else "POST", "/api/windows" if i else "/api/events", body, headers
            )
            response = conn.getresponse()
            data = json.loads(response.read())
            if response.status != 200 or (not i and data.get("inserted") != 1):
                raise RuntimeError((response.status, i))
            return perf_counter() - start, data

    reads, writes = [], []
    with (
        make_server("127.0.0.1", 0, None, handler_class=Quiet) as server,
        closing(connect(path)) as db,
        ThreadPoolExecutor(5) as pool,
    ):
        contexts = sample()
        ready = Future()

        def serve():
            try:
                with closing(connect(path)) as api_db:
                    server.set_app(application(api_db, contexts, b"", users=users))
                    ready.set_result(None)
                    server.serve_forever(0.05)
            except Exception as exc:
                if ready.done():
                    raise
                ready.set_exception(exc)

        thread = Thread(target=serve, daemon=True)
        thread.start()
        ready.result(timeout=30)
        try:
            previous = exposure(db)
            start = perf_counter()
            for n, event in enumerate(events):
                sleep(max(0, start + n * interval - perf_counter()))
                writer = pool.submit(request, 0, event)
                readers = [pool.submit(request, i) for i in range(1, 5)]
                writes.append(writer.result()[0])
                results = [r.result() for r in readers]
                current = exposure(db)
                for elapsed, body in results:
                    if body not in (previous, current):
                        raise RuntimeError("Inconsistent window")
                    reads.append(elapsed)
                previous = current
            if request(1)[1] != previous:
                raise RuntimeError("Stale final window")
            duration = perf_counter() - start
        finally:
            server.shutdown()
            thread.join()
    recovery = drill(path)
    if recovery["restore"]["rows"]["events"] != seed + rounds:
        raise RuntimeError("Unexpected restored count")
    return {
        "seconds": round(duration, 3),
        "reads": len(reads),
        "writes": len(writes),
        "read": latency(reads),
        "write": latency(writes),
        "recovery": recovery,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(exercise(Path(tmp) / "mixed.sqlite"), indent=2))
