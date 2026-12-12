from pathlib import Path

import pytest

from scripts.review import render


def test_replay():
    lines = Path("data/generated/historical_incident_contexts.jsonl").read_text().splitlines()
    page = render(lines)
    assert "PULSE-HIST-" in page and "/*DATA*/" not in page
    assert "</script><script>" not in render(
        [lines[0].replace("Merchandising", "</script><script>")]
    )
    for invalid in ([], lines * 2, ["{}"]):
        with pytest.raises(ValueError):
            render(invalid)
