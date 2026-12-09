"""Unit tests for financial exposure estimation."""

import pytest

from pulse.intelligence.impact import estimate_impact


def test_financial_impact():
    result = estimate_impact(600, 1000)

    assert result.observed_gap_usd == 400
    assert result.gap_pct == 40
    assert result.projected_exposure_usd == 400
    assert result.conservative_recovery_usd == 100
    assert result.moderate_recovery_usd == 200
    assert result.optimistic_recovery_usd == 300


def test_no_revenue_gap():
    result = estimate_impact(1000, 1000)

    assert result.observed_gap_usd == 0
    assert result.gap_pct == 0
    assert result.projected_exposure_usd == 0


def test_revenue_above_expectation():
    result = estimate_impact(1200, 1000)

    assert result.observed_gap_usd == 0
    assert result.gap_pct == 0
    assert result.moderate_recovery_usd == 0


def test_complete_revenue_disruption():
    result = estimate_impact(0, 1000)

    assert result.observed_gap_usd == 1000
    assert result.gap_pct == 100
    assert result.optimistic_recovery_usd == 750


def test_extended_exposure_projection():
    result = estimate_impact(
        actual_revenue=600,
        expected_revenue=1000,
        duration_hours=24,
        projection_hours=72,
    )

    assert result.projected_exposure_usd == 1200


def test_short_exposure_projection():
    result = estimate_impact(
        actual_revenue=600,
        expected_revenue=1000,
        duration_hours=24,
        projection_hours=6,
    )

    assert result.projected_exposure_usd == 100


def test_financial_rounding():
    result = estimate_impact(666.666, 1000)

    assert result.observed_gap_usd == 333.33
    assert result.gap_pct == 33.33
    assert result.conservative_recovery_usd == 83.33
    assert result.moderate_recovery_usd == 166.67
    assert result.optimistic_recovery_usd == 250.00


@pytest.mark.parametrize(
    "actual,expected,duration,projection",
    [
        (-100, 1000, 24, 24),
        (100, 0, 24, 24),
        (100, -1000, 24, 24),
        (100, 1000, 0, 24),
        (100, 1000, -1, 24),
        (100, 1000, 24, 0),
        (100, 1000, 24, -1),
        (float("nan"), 1000, 24, 24),
        (100, float("nan"), 24, 24),
        (float("inf"), 1000, 24, 24),
        (100, 1000, float("inf"), 24),
        (100, 1000, 24, float("nan")),
    ],
)
def test_invalid_financial_inputs(actual, expected, duration, projection):
    with pytest.raises(ValueError):
        estimate_impact(
            actual,
            expected,
            duration,
            projection,
        )
