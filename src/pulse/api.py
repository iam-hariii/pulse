"""Single-user local API. Never expose the development server publicly."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from wsgiref.simple_server import make_server

from pydantic import BaseModel, ConfigDict, Field

from pulse.agents.context import IncidentContext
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


def application(db, contexts, page):
    cases = {c.incident_id: c for c in contexts}
    version = hashlib.sha256("".join(c.model_dump_json() for c in contexts).encode()).hexdigest()
    db.execute(
        "CREATE TABLE IF NOT EXISTS reviews(version TEXT,id TEXT,step INTEGER,body TEXT,PRIMARY KEY(version,id,step))"
    )

    def record(review):
        case = cases.get(review.id)
        if not case or review.action not in case.response.recommended_actions:
            raise ValueError("Unknown incident or action")
        measured = review.state == "Measured"
        if (review.before is not None) != measured or (review.after is not None) != measured:
            raise ValueError("Measurements required only for outcomes")
        with db:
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
            item.update(
                time=datetime.now(UTC).isoformat(),
                metric=case.response.verification_metric,
                delta=review.after - review.before if measured else None,
            )
            db.execute(
                "INSERT INTO reviews VALUES(?,?,?,?)",
                (version, review.id, int(measured), json.dumps(item)),
            )
            return 201, item

    def dispatch(env):
        path = env["PATH_INFO"]
        if env["REQUEST_METHOD"] == "GET":
            if path == "/":
                return 200, page
            if path == "/health":
                return 200, {"incidents": len(cases), "status": "ok"}
            if path == "/api/reviews":
                return 200, [
                    json.loads(x[0])
                    for x in db.execute(
                        "SELECT body FROM reviews WHERE version=? ORDER BY rowid", (version,)
                    )
                ]
            if path == "/api/windows":
                return 200, exposure(db)
        if env["REQUEST_METHOD"] == "POST" and path in ("/api/reviews", "/api/events"):
            if env.get("CONTENT_TYPE") != "application/json" or env.get("HTTP_X_PULSE") != "local":
                return 400, {"error": "Expected local JSON request"}
            size = int(env.get("CONTENT_LENGTH") or 0)
            if not 0 < size <= 65536:
                raise ValueError()
            body = env["wsgi.input"].read(size)
            if path == "/api/events":
                return 200, ingest(db, "incident", [body.decode()])
            return record(Review.model_validate_json(body))
        return 404, {"error": "Unknown route"}

    def app(env, start):
        try:
            status, data = dispatch(env)
        except (ValueError, RecursionError):
            status, data = 400, {"error": "Invalid request"}
        html = isinstance(data, bytes)
        from http import HTTPStatus

        start(
            f"{status} {HTTPStatus(status).phrase}",
            [
                ("Content-Type", "text/html; charset=utf-8" if html else "application/json"),
                ("Cache-Control", "no-store"),
                ("X-Frame-Options", "DENY"),
            ],
        )
        return [data if html else json.dumps(data).encode()]

    return app


def create_app():
    path = Path("data/generated")
    contexts = [
        IncidentContext.model_validate_json(x)
        for x in (path / "historical_incident_contexts.jsonl")
        .read_text(encoding="utf8")
        .splitlines()
    ]
    db = connect(path / "payments.sqlite")
    return application(db, contexts, Path("Pulse.html").read_bytes())


if __name__ == "__main__":
    app = create_app()
    with make_server("127.0.0.1", 8765, app) as httpd:
        print("Pulse on http://127.0.0.1:8765")
        httpd.serve_forever()
