"""Exercise the published examples without touching a running service."""

import io
import json
import re
from contextlib import closing
from pathlib import Path

import pytest

from pulse.api import application
from pulse.stream import connect
from scripts.evaluate_ai import sample


def test_local_documentation_links():
    for page in [Path("README.md"), *Path("docs").rglob("*.md")]:
        for link in re.findall(r"\]\(([^)]+)\)", page.read_text(encoding="utf8")):
            if link.startswith(("http://", "https://")):
                continue
            target, _, anchor = link.partition("#")
            path = page.parent / target if target else page
            assert path.exists(), (page, link)
            if anchor:
                headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf8"), re.MULTILINE)
                assert anchor in [h.lower().replace(" ", "-") for h in headings]


def test_published_case_and_examples():
    examples = re.findall(
        r"```json\n(.*?)\n```", Path("docs/api.md").read_text(encoding="utf8"), re.DOTALL
    )
    event, approval, measurement = [json.loads(s) for s in examples]
    cases = sample()
    assert sum(c.financial.revenue_gap_usd for c in cases) == pytest.approx(42702.94)
    case = next(c for c in cases if c.incident_id == approval["id"])
    assert case.financial.revenue_gap_usd == pytest.approx(6322.14)
    assert case.hypotheses[0].deviation_pct == pytest.approx(-53.4325)
    with closing(connect(":memory:")) as db:
        app = application(db, cases, b"demo")

        def post(path, item, expected):
            body = json.dumps(item).encode()
            env = {
                "PATH_INFO": path,
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": "application/json",
                "HTTP_X_PULSE": "local",
                "CONTENT_LENGTH": str(len(body)),
                "wsgi.input": io.BytesIO(body),
            }
            status = []
            reply = app(env, lambda code, headers: status.append(int(code[:3])))
            assert status == [expected]
            return json.loads(reply[0])

        assert post("/api/events", event, 200)["inserted"] == 1
        assert post("/api/events", event, 200)["duplicates"] == 1
        assert post("/api/events", {**event, "amount_minor": 0}, 200)["rejected"] == 1
        post("/api/reviews", approval, 201)
        post("/api/reviews", approval, 409)
        assert post("/api/reviews", measurement, 201)["delta"] == pytest.approx(0.04)
