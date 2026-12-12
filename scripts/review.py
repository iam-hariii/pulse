"""Build the offline incident review console from validated historical evidence."""

import json
from pathlib import Path

from pulse.agents.context import IncidentContext


def render(lines):
    rows = [IncidentContext.model_validate_json(line) for line in lines if line.strip()]
    if not rows or len({r.incident_id for r in rows}) != len(rows):
        raise ValueError("Expected unique incidents and a nonempty batch")
    rows.sort(key=lambda r: (r.priority.value, -r.financial.revenue_gap_usd))
    data = json.dumps([r.model_dump(mode="json") for r in rows], allow_nan=False)
    template = Path(__file__).resolve().parents[1] / "frontend" / "review.html"
    page = template.read_text(encoding="utf8")
    if all(r.source_type == "synthetic" for r in rows):
        page = page.replace("GA4 SAMPLE", "SYNTHETIC DEMO").replace(
            "Historical replay", "Simulation"
        )
    return page.replace("/*DATA*/", data.replace("<", r"\u003c"))


if __name__ == "__main__":
    source = Path("data/generated/historical_incident_contexts.jsonl")
    page = render(source.read_text(encoding="utf8").splitlines())
    Path("Pulse.html").write_text(page, encoding="utf8")
