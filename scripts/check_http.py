"""Verify HTTP responses over a temporary loopback socket."""

import json
import os
from threading import Thread, local
from urllib.request import urlopen
from wsgiref.simple_server import make_server

from pulse.api import create_app


def main():
    os.environ.setdefault("PULSE_LOCAL_DEMO", "1")
    state = local()

    def dispatch(env, start):
        if not hasattr(state, "app"):
            state.app = create_app()
        return state.app(env, start)

    with make_server("127.0.0.1", 0, dispatch) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            for path in ["/health", "/api/windows", "/api/reviews", "/"]:
                with urlopen(url + path, timeout=10) as response:
                    body = response.read()
                    assert response.status == 200
                    if path == "/":
                        assert b"<script>" in body
                    elif path == "/health":
                        assert json.loads(body)["status"] == "ok"
                    else:
                        assert isinstance(json.loads(body), list)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
