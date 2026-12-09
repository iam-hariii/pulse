"""Unit tests for business priority classification."""

import pytest

from pulse.intelligence.anomaly import Severity
from pulse.intelligence.priority import (
    Priority,
    PriorityPolicy,
    classify_priority,
)


@pytest.mark.parametrize(
    "severity,gap,decline,expected",
    [
        (Severity.CRITICAL, 6000, 85, Priority.P0),
        (Severity.CRITICAL, 5000, 50, Priority.P0),
        (Severity.CRITICAL, 3000, 60, Priority.P1),
        (Severity.WARNING, 6000, 50, Priority.P1),
        (Severity.WARNING, 5000, 50, Priority.P1),
        (Severity.WARNING, 2000, 85, Priority.P1),
        (Severity.WARNING, 2000, 80, Priority.P1),
        (Severity.WARNING, 4999, 79, Priority.P2),
        (Severity.WARNING, 2000, 50, Priority.P2),
        (Severity.NORMAL, 0, 0, Priority.P3),
        (
            Severity.INSUFFICIENT_DATA,
            0,
            0,
            Priority.UNASSESSED,
        ),
    ],
)
def test_priority_classification(severity, gap, decline, expected):
    result = classify_priority(severity, gap, decline)

    assert result.priority == expected
    assert result.recommended_action


def test_custom_financial_threshold():
    policy = PriorityPolicy(high_gap_usd=10000)

    result = classify_priority(Severity.CRITICAL, 6000, 70, policy)

    assert result.priority == Priority.P1


def test_custom_decline_threshold():
    policy = PriorityPolicy(severe_decline_pct=90)

    result = classify_priority(Severity.WARNING, 2000, 85, policy)

    assert result.priority == Priority.P2


@pytest.mark.parametrize(
    "gap,decline",
    [
        (-100, 50),
        (1000, -10),
        (1000, 101),
        (float("nan"), 50),
        (float("inf"), 50),
        (1000, float("nan")),
        (1000, float("inf")),
    ],
)
def test_invalid_priority_inputs(gap, decline):
    with pytest.raises(ValueError):
        classify_priority(Severity.WARNING, gap, decline)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"high_gap_usd": 0},
        {"high_gap_usd": -100},
        {"high_gap_usd": float("nan")},
        {"high_gap_usd": float("inf")},
        {"severe_decline_pct": 0},
        {"severe_decline_pct": 101},
        {"severe_decline_pct": float("nan")},
    ],
)
def test_invalid_priority_policy(kwargs):
    with pytest.raises(ValueError):
        PriorityPolicy(**kwargs)
