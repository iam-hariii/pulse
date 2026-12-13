import csv
from pathlib import Path

import pytest

from pulse.agents.context import IncidentContext
from pulse.forecast import forecast
from scripts.review import render
from scripts.synthetic_demo import generate


def test_standalone_demo(tmp_path):
    generate(tmp_path)
    with (tmp_path / "data/raw/historical_daily_metrics.csv").open() as stream:
        assert forecast(csv.DictReader(stream))["next_day"] == "2026-03-05"
    path = tmp_path / "data/generated/historical_incident_contexts.jsonl"
    lines = path.read_text().splitlines()
    cases = [IncidentContext.model_validate_json(line) for line in lines]
    assert len(cases) == 3 and all(c.source_type == "synthetic" for c in cases)
    assert sum(c.financial.revenue_gap_usd for c in cases) == 800
    page = render(lines)
    assert "SYNTHETIC DEMO" in page and "GA4 SAMPLE" not in page
    with pytest.raises(FileExistsError):
        generate(tmp_path)


def test_container_distribution_boundary():
    docker = Path("Dockerfile").read_text()
    assert "fixtures/" not in docker and "docs/media" not in docker
    assert "scripts.synthetic_demo" in docker and "LICENSE NOTICE" in docker
    assert "MIT License" in Path("LICENSE").read_text()


def test_runtime_version_matches_package():
    import tomllib

    import pulse

    metadata = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf8"))
    assert pulse.__version__ == metadata["project"]["version"]
