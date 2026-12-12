"""Build the local Pulse evidence pack. Live providers require explicit opt-in."""

import argparse
import csv
import json
from pathlib import Path
from time import perf_counter

from pulse.agents.context import IncidentContext
from pulse.agents.investigation import run
from pulse.forecast import forecast
from pulse.stream import connect, exposure, ingest
from scripts.review import render


def build(configured=False, recovery=0.25):
    folder = Path("data/generated")
    lines = (folder / "historical_incident_contexts.jsonl").read_text(encoding="utf8").splitlines()
    page = render(lines)
    rows = [IncidentContext.model_validate_json(line) for line in lines]
    result = {"investigations": run(rows, configured), "recovery_fraction": recovery}
    with open("data/raw/historical_daily_metrics.csv", encoding="utf-8-sig") as file:
        result["forecast"] = forecast(csv.DictReader(file))
    db = connect(folder / "payments.sqlite")
    try:
        started = perf_counter()
        for stream in ("baseline", "incident"):
            with (folder / (stream + ".jsonl")).open(encoding="utf8") as events:
                result[stream] = ingest(db, stream, events)
        result["ingest_seconds"] = round(perf_counter() - started, 3)
        result["windows"] = exposure(db, recovery)
    finally:
        db.close()
    report = json.dumps(result, indent=2, allow_nan=False)
    (folder / "analysis.json").write_text(report, encoding="utf8")
    Path("Pulse.html").write_text(
        page.replace("/*REPORT*/null", report.replace("<", r"\u003c")), encoding="utf8"
    )
    print(result["forecast"], result["baseline"], result["incident"], result["ingest_seconds"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--configured-provider", action="store_true")
    parser.add_argument("--recovery", type=float, default=0.25)
    args = parser.parse_args()
    build(args.configured_provider, args.recovery)
