"""Release decisions remain reproducible without provider credentials."""

from pulse.agents.investigation import baseline, run
from scripts.evaluate_ai import sample


def test_release_investigations_use_rules():
    cases = list(sample())
    assert len(cases) == 11
    results = run(cases)
    assert results == [baseline(case) for case in cases]
    assert all(row["mode"] == "rules" and row["approval_required"] for row in results)
