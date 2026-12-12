import asyncio
import json

import pytest

from pulse.agents.providers.mock import MockBehavior, MockLLMProvider
from scripts.evaluate_gemini import evaluate


def test_bounded_evaluation():
    provider = MockLLMProvider(
        response_content=json.dumps({"incident_id": "PULSE-HIST-20201220", "rank": 1, "action": 1})
    )
    result = asyncio.run(evaluate(provider, 2))
    assert result["accepted"] == result["matches_rules"] == 1
    assert result["cases"][1]["matches_rules"] is None
    assert result["cases"][1]["action_index"] is None
    assert len(provider.requests) == 2
    assert "user_prompt" not in json.dumps(result)


def test_stop_at_quota():
    provider = MockLLMProvider(behavior=MockBehavior.RATE_LIMIT)
    with pytest.raises(ValueError):
        asyncio.run(evaluate(provider, 12))
    report = asyncio.run(evaluate(provider, 11))
    assert len(provider.requests) == report["attempted"] == 1
    assert report["accepted"] == 0
    assert report["usage"]["missing_usage"] == 1


def test_skip_previously_evaluated_case():
    provider = MockLLMProvider(behavior=MockBehavior.TIMEOUT)
    with pytest.raises(ValueError):
        asyncio.run(evaluate(provider, 11, skip=1))
    with pytest.raises(ValueError):
        asyncio.run(evaluate(provider, 1, skip=-1))
    assert len(provider.requests) == 0
    result = asyncio.run(evaluate(provider, 10, skip=1))
    assert result["attempted"] == 10
    ids = {case["incident_id"] for case in result["cases"]}
    assert len(ids) == 10 and "PULSE-HIST-20201220" not in ids
