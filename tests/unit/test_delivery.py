import asyncio
import csv
import io
import json
from pathlib import Path

import pytest

from pulse.agents.context import IncidentContext
from pulse.agents.investigation import investigate
from pulse.agents.providers.mock import MockLLMProvider
from pulse.api import application
from pulse.forecast import forecast
from pulse.stream import connect, exposure, ingest


@pytest.fixture
def case():
    return IncidentContext.model_validate_json(
        Path("data/generated/historical_incident_contexts.jsonl")
        .read_text(encoding="utf8")
        .splitlines()[0]
    )


@pytest.mark.parametrize(
    "change",
    [{}, {"rank": 99}, {"action": 0}, {"action": True}, {"incident_id": "other"}, {"gap_usd": 0}],
)
def test_guard(case, change):
    body = {"incident_id": case.incident_id, "rank": 1, "action": 1, **change}
    result = asyncio.run(investigate(case, MockLLMProvider(response_content=json.dumps(body))))
    assert result["mode"] == ("rules" if change else "mock")
    assert result["approval_required"] and result["gap_usd"] == case.financial.revenue_gap_usd


def test_stream():
    db = connect(":memory:")
    with open("data/generated/incident.jsonl") as file:
        row = json.loads(next(line for line in file if "payment_failed" in line))
    original = json.dumps(row)
    assert (
        ingest(db, "baseline", [json.dumps(dict(row, event_type="payment_success"))])["inserted"]
        == 1
    )
    stats = ingest(
        db,
        "incident",
        [
            original,
            original,
            json.dumps(dict(row, region="other")),
            "{}",
            json.dumps(dict(row, schema_version="9")),
        ],
    )
    assert stats == {"inserted": 1, "duplicates": 1, "rejected": 3}
    assert exposure(db, 1)[1]["scenario_minor"] == row["amount_minor"]
    with pytest.raises(ValueError):
        exposure(db, -1)


def test_forecast():
    with open("data/raw/historical_daily_metrics.csv", encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert forecast(rows)["holdout_days"] == 32
    with pytest.raises(ValueError):
        forecast(rows[:20] + rows[21:])


def test_api(case, tmp_path):
    path = tmp_path / "local.db"
    db = connect(path)
    app = application(db, [case], b"page")

    def call(body=None, path="/api/reviews"):
        data = json.dumps(body).encode()
        env = {
            "PATH_INFO": path,
            "REQUEST_METHOD": "POST" if body else "GET",
            "CONTENT_TYPE": "application/json",
            "HTTP_X_PULSE": "local",
            "CONTENT_LENGTH": str(len(data)),
            "wsgi.input": io.BytesIO(data),
        }
        codes = []
        reply = app(env, lambda status, headers: codes.append(int(status[:3])))
        return codes[0], json.loads(reply[0])

    item = {
        "id": case.incident_id,
        "action": case.response.recommended_actions[0],
        "reviewer": "tester",
        "note": "review",
        "state": "Approved",
    }
    measured = dict(item, state="Measured", before=1, after=3)
    assert call(measured)[0] == 409
    assert call(dict(item, action="unknown"))[0] == 400
    assert call(item)[0] == 201
    assert call(item)[0] == 409
    assert call(measured)[1]["delta"] == 2
    assert call(measured)[0] == 409
    db.close()
    db = connect(path)
    app = application(db, [case], b"page")
    assert len(call()[1]) == 2
    assert call(path="/health")[1]["status"] == "ok"
    assert call({"bad": 1}, "/api/events")[1]["rejected"] == 1
    db.close()
