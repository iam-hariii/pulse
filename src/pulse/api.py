"""Single-process review API. Never expose the development server publicly."""

import base64
import hashlib
import json
import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from wsgiref.simple_server import make_server

from pydantic import BaseModel, ConfigDict, Field

from pulse.access import Limits, accounts, authenticate, permitted
from pulse.agents.context import IncidentContext
from pulse.operations import instrument
from pulse.stream import connect, exposure, ingest


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    id: str
    reviewer: str = Field(min_length=1, max_length=120)
    note: str = Field(min_length=1, max_length=2000)
    action: str
    state: Literal["Approved", "Rejected", "Measured"]
    before: float | None = Field(default=None, ge=0, strict=True)
    after: float | None = Field(default=None, ge=0, strict=True)


def page_policy(page):
    # Permit only the dashboard script and stylesheet embedded by the build.
    def source(tag):
        start = b"<" + tag + b">"
        end = b"</" + tag + b">"
        if page.count(start) != 1 or page.count(end) != 1:
            return "'none'"
        body = page.split(start, 1)[1].split(end, 1)[0]
        normalized = body.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        digest = base64.b64encode(hashlib.sha256(normalized).digest()).decode()
        return f"'sha256-{digest}'"

    return (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'none'; connect-src 'self'; "
        f"script-src {source(b'script')}; style-src {source(b'style')}"
    )


def application(db, contexts, page, *, users=None):
    policy = page_policy(page)
    cases = {c.incident_id: c for c in contexts}
    version = hashlib.sha256("".join(c.model_dump_json() for c in contexts).encode()).hexdigest()
    db.execute(
        "CREATE TABLE IF NOT EXISTS reviews(version TEXT,id TEXT,step INTEGER,body TEXT,PRIMARY KEY(version,id,step))"
    )

    db.execute("""CREATE TABLE IF NOT EXISTS review_audit(
        version TEXT, incident TEXT, actor TEXT, decision TEXT, recorded_at TEXT)""")

    def record(review):
        case = cases.get(review.id)
        if not case or review.action not in case.response.recommended_actions:
            raise ValueError("Unknown incident or action")
        measured = review.state == "Measured"
        if (review.before is not None) != measured or (review.after is not None) != measured:
            raise ValueError("Measurements required only for outcomes")
        with db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT body FROM reviews WHERE version=? AND id=? ORDER BY step DESC LIMIT 1",
                (version, review.id),
            ).fetchone()
            prior = json.loads(previous[0]) if previous else {}
            if (
                measured
                and (prior.get("state") != "Approved" or prior.get("action") != review.action)
            ) or (not measured and prior):
                return 409, {"error": "Invalid transition. Reload the page."}
            item = review.model_dump()
            item["authenticated"] = users is not None
            item.update(
                time=datetime.now(UTC).isoformat(),
                metric=case.response.verification_metric,
                delta=review.after - review.before if measured else None,
            )
            db.execute(
                "INSERT INTO reviews VALUES(?,?,?,?)",
                (version, review.id, int(measured), json.dumps(item)),
            )
            db.execute(
                "INSERT INTO review_audit VALUES(?,?,?,?,?)",
                (version, review.id, review.reviewer, review.state, item["time"]),
            )
            return 201, item

    cached_version = None
    cached_windows = None

    def window_payload():
        # SQLite data_version changes on other connections' commits.
        # total_changes also covers events posted through this connection.
        nonlocal cached_version, cached_windows
        revision = (db.total_changes, db.execute("PRAGMA data_version").fetchone()[0])
        if not db.in_transaction and revision == cached_version:
            return cached_windows
        payload = json.dumps(exposure(db)).encode()
        if not db.in_transaction and len(payload) <= 4 * 1024 * 1024:
            cached_version, cached_windows = revision, payload
        return payload

    def dispatch(env):
        path = env["PATH_INFO"]
        if env["REQUEST_METHOD"] == "GET":
            if path == "/":
                return 200, page
            if path == "/health":
                return 200, {"status": "ok"}
            if path == "/api/reviews":
                return 200, [
                    json.loads(x[0])
                    for x in db.execute(
                        "SELECT body FROM reviews WHERE version=? ORDER BY rowid", (version,)
                    )
                ]
            if path == "/api/windows":
                return 200, window_payload()
        if env["REQUEST_METHOD"] == "POST" and path in ("/api/reviews", "/api/events"):
            if env.get("CONTENT_TYPE") != "application/json" or env.get("HTTP_X_PULSE") != "local":
                return 400, {"error": "Expected local JSON request"}
            size = int(env.get("CONTENT_LENGTH") or 0)
            if not 0 < size <= 65536:
                raise ValueError()
            body = env["wsgi.input"].read(size)
            if path == "/api/events":
                return 200, ingest(db, "incident", [body.decode()])
            review = Review.model_validate_json(body)
            if users is not None and review.reviewer != env["pulse.actor"]:
                return 403, {"error": "Reviewer must match signed-in account"}
            return record(review)
        return 404, {"error": "Unknown route"}

    limits = Limits()

    def handle(env):
        path = env["PATH_INFO"]
        method = env["REQUEST_METHOD"]
        if path == "/health" and method == "GET":
            return dispatch(env)
        if users is not None:
            name = authenticate(env.get("HTTP_AUTHORIZATION", ""), users)
            if not name:
                if not limits.allow(("anonymous", env.get("REMOTE_ADDR", "unknown")), 20):
                    return 429, {"error": "Too many requests"}
                return 401, {"error": "Sign in required"}
            env["pulse.actor"] = name
            role = users[name].role
            if not limits.allow(("account", name), 120):
                return 429, {"error": "Too many requests"}
            if not permitted(role, method, path):
                return 403, {"error": "Access denied"}
        if path == "/api/session" and method == "GET":
            return 200, {
                "name": env.get("pulse.actor"),
                "role": role if users is not None else "demo",
            }
        return dispatch(env)

    def app(env, start):
        try:
            status, data = handle(env)
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", 0) & 255 not in (
                sqlite3.SQLITE_BUSY,
                sqlite3.SQLITE_LOCKED,
            ):
                raise
            status, data = 503, {"error": "Storage busy"}
        except (ValueError, RecursionError):
            status, data = 400, {"error": "Invalid request"}
        extra = []
        if status == 401:
            extra.append(("WWW-Authenticate", 'Basic realm="Pulse"'))
        if status in (429, 503):
            extra.append(("Retry-After", "60" if status == 429 else "2"))
        if users is not None and (env["REQUEST_METHOD"] != "GET" or status >= 400):
            path = env["PATH_INFO"]
            print(
                json.dumps(
                    {
                        "time": datetime.now(UTC).isoformat(),
                        "actor": env.get("pulse.actor"),
                        "route": path
                        if path
                        in ("/api/events", "/api/reviews", "/api/windows", "/api/session", "/")
                        else "other",
                        "status": status,
                        "method": env["REQUEST_METHOD"][:12],
                    }
                ),
                file=sys.stderr,
                flush=True,
            )

        html = data is page
        from http import HTTPStatus

        start(
            f"{status} {HTTPStatus(status).phrase}",
            [
                ("Content-Type", "text/html; charset=utf-8" if html else "application/json"),
                *extra,
                ("X-Content-Type-Options", "nosniff"),
                (
                    "Content-Security-Policy",
                    policy if html else "default-src 'none'; frame-ancestors 'none'",
                ),
                ("Referrer-Policy", "no-referrer"),
                ("Cache-Control", "no-store"),
                ("X-Frame-Options", "DENY"),
            ],
        )
        return [data if isinstance(data, bytes) else json.dumps(data).encode()]

    return instrument(app)


def create_app():
    path = Path("data/generated")
    contexts = [
        IncidentContext.model_validate_json(x)
        for x in (path / "historical_incident_contexts.jsonl")
        .read_text(encoding="utf8")
        .splitlines()
    ]
    users = accounts()
    db = connect(path / "payments.sqlite")
    db.execute("PRAGMA journal_mode=WAL")
    return application(db, contexts, Path("Pulse.html").read_bytes(), users=users)


if __name__ == "__main__":
    os.environ.setdefault("PULSE_LOCAL_DEMO", "1")
    app = create_app()
    with make_server("127.0.0.1", 8765, app) as httpd:
        print("Pulse on http://127.0.0.1:8765")
        httpd.serve_forever()
