import asyncio
from decimal import Decimal

import pytest

from scripts.evaluate_ai import evaluate, sample, usage_summary


def test_scenarios():
    report = asyncio.run(evaluate(sample()))
    assert report["checks"] == 132
    assert report["failures"] == []
    assert report["simulated_usage"]["missing_usage"] == 33
    assert report["simulated_usage"]["reported_usage_estimate_usd"] is None


def test_usage_cost():
    rates = Decimal("1.50"), Decimal("3.00")
    rows = [{"usage": {"input_tokens": 100, "output_tokens": 50}}, {"fallback": "TimeoutError"}]
    summary = usage_summary(rows, rates)
    assert Decimal(summary["reported_usage_estimate_usd"]) == Decimal("0.0003")
    assert summary["missing_usage"] == 1
    assert usage_summary([{}], rates)["reported_usage_estimate_usd"] is None
    with pytest.raises(ValueError):
        usage_summary(rows, (Decimal(-1), Decimal(0)))
