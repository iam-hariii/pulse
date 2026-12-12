import base64
import hashlib
import io
import json
import sqlite3
from contextlib import closing

import pytest

from pulse.access import Account, Limits, accounts
from pulse.api import application
from pulse.stream import connect
from scripts.evaluate_ai import sample

TOKEN = "a" * 43


@pytest.fixture
def service(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    row = sample()[0]
    users = {
        name: Account(role=name, digest=hashlib.sha256(TOKEN.encode()).hexdigest())
        for name in ("viewer", "reviewer", "producer")
    }
    app = application(db, [row], b"dashboard", users=users)

    def call(name="", path="/", body=None, token=TOKEN):
        data = json.dumps(body).encode()
        env = {
            "PATH_INFO": path,
            "REQUEST_METHOD": "GET" if body is None else "POST",
            "HTTP_AUTHORIZATION": "Basic " + base64.b64encode(f"{name}:{token}".encode()).decode(),
            "CONTENT_LENGTH": str(len(data)),
            "CONTENT_TYPE": "application/json",
            "HTTP_X_PULSE": "local",
            "wsgi.input": io.BytesIO(data),
        }
        response = []
        app(env, lambda code, headers: response.extend((int(code[:3]), dict(headers))))
        return response

    with closing(db):
        yield (
            call,
            db,
            {
                "id": row.incident_id,
                "action": row.response.recommended_actions[0],
                "reviewer": "reviewer",
                "note": "private evidence",
                "state": "Approved",
            },
        )


def test_roles(service, capsys):
    call, db, item = service
    assert call(path="/health")[0] == 200
    assert call()[1]["WWW-Authenticate"].startswith("Basic")
    assert call("reviewer", token="wrong")[0] == 401
    assert call("viewer")[0] == 200
    assert call("producer")[0] == 403
    assert call("viewer", "/api/reviews", item)[0] == 403
    assert call("reviewer", "/api/events", {})[0] == 403
    assert call("producer", "/api/events", {})[0] == 200
    assert call("reviewer", "/api/reviews", dict(item, reviewer="viewer"))[0] == 403
    assert call("reviewer", "/api/reviews", item)[0] == 201
    assert call("reviewer", "/api/reviews", item)[0] == 409
    assert db.execute("SELECT actor,decision FROM review_audit").fetchall() == [
        ("reviewer", "Approved")
    ]
    log = capsys.readouterr().err
    assert TOKEN not in log and "private evidence" not in log


def test_rollback(service):
    call, db, item = service
    db.execute(
        "CREATE TRIGGER stop BEFORE INSERT ON review_audit BEGIN SELECT RAISE(ABORT,'test'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        call("reviewer", "/api/reviews", item)
    assert not db.execute("SELECT * FROM reviews").fetchall()


def test_rate_limit(service, monkeypatch):
    call, _, _ = service
    for _ in range(20):
        assert call()[0] == 401
    assert call()[0] == 429
    assert call("viewer")[0] == 200
    clock = iter([0, 1, 60])
    monkeypatch.setattr("pulse.access.time.monotonic", lambda: next(clock))
    limit = Limits()
    assert limit.allow("a", 1)
    assert not limit.allow("a", 1)
    assert limit.allow("a", 1)


def test_fail_closed(monkeypatch, tmp_path):
    monkeypatch.delenv("PULSE_LOCAL_DEMO", raising=False)
    monkeypatch.delenv("PULSE_ACCOUNTS_FILE", raising=False)
    with pytest.raises(RuntimeError):
        accounts()
    monkeypatch.setenv("PULSE_LOCAL_DEMO", "1")
    assert accounts() is None
    path = tmp_path / "accounts.json"
    monkeypatch.setenv("PULSE_ACCOUNTS_FILE", str(path))
    path.write_text("{}")
    with pytest.raises(ValueError):
        accounts()


def test_protected_http(tmp_path, monkeypatch, capsys):
    import sys
    from threading import Thread
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    from wsgiref.simple_server import make_server

    from pulse.access import main
    from pulse.api import create_app

    row = sample()[0]
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data" / "generated"
    data.mkdir(parents=True)
    (data / "historical_incident_contexts.jsonl").write_text(row.model_dump_json(), encoding="utf8")
    (tmp_path / "Pulse.html").write_bytes(b"protected page")
    path = tmp_path / "accounts.json"
    monkeypatch.setattr(sys, "argv", ["pulse.access", "alex", "reviewer", str(path)])
    main()
    token = capsys.readouterr().out.splitlines()[-1]
    assert token not in path.read_text()
    monkeypatch.setenv("PULSE_ACCOUNTS_FILE", str(path))
    monkeypatch.setenv("PULSE_LOCAL_DEMO", "1")
    with make_server("127.0.0.1", 0, None) as server:

        def serve():
            server.set_app(create_app())
            server.serve_forever(poll_interval=0.05)

        thread = Thread(target=serve, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            with pytest.raises(HTTPError) as failed:
                urlopen(url, timeout=10)
            assert failed.value.code == 401
            headers = {
                "Authorization": "Basic " + base64.b64encode(f"alex:{token}".encode()).decode(),
                "Content-Type": "application/json",
                "X-Pulse": "local",
            }
            with urlopen(Request(url + "/api/session", headers=headers), timeout=10) as response:
                assert json.load(response) == {"name": "alex", "role": "reviewer"}
            body = {
                "id": row.incident_id,
                "action": row.response.recommended_actions[0],
                "reviewer": "alex",
                "state": "Approved",
                "note": "test",
            }
            with urlopen(
                Request(url + "/api/reviews", headers=headers, data=json.dumps(body).encode()),
                timeout=10,
            ) as response:
                assert response.status == 201
                assert json.load(response)["authenticated"] is True
        finally:
            server.shutdown()
            thread.join()
    with closing(sqlite3.connect(data / "payments.sqlite")) as db:
        assert db.execute("SELECT actor FROM review_audit").fetchall() == [("alex",)]
