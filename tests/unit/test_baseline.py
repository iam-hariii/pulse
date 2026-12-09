"""Unit tests for rolling business metric baselines."""

import pytest

from pulse.intelligence.baseline import calculate_baseline


def test_stable_baseline():
    result = calculate_baseline(100, [100] * 14)

    assert result.actual == 100
    assert result.expected == 100
    assert result.stddev == 0
    assert result.deviation_pct == 0
    assert result.z_score is None
    assert result.observations == 14


def test_revenue_decline():
    result = calculate_baseline(50, [100] * 14)

    assert result.expected == 100
    assert result.deviation_pct == -50


def test_revenue_growth():
    result = calculate_baseline(150, [100] * 14)

    assert result.deviation_pct == 50


def test_variable_baseline():
    result = calculate_baseline(70, [80, 100, 120], window=3)

    assert result.expected == 100
    assert result.stddev == 20
    assert result.deviation_pct == -30
    assert result.z_score == pytest.approx(-1.5)


def test_insufficient_history():
    result = calculate_baseline(100, [100] * 13)

    assert result.expected is None
    assert result.stddev is None
    assert result.deviation_pct is None
    assert result.z_score is None
    assert result.observations == 13


def test_empty_history():
    result = calculate_baseline(100, [])

    assert result.expected is None
    assert result.observations == 0


def test_rolling_window():
    history = [999, 999] + [100] * 14

    result = calculate_baseline(80, history)

    assert result.expected == 100
    assert result.observations == 14
    assert result.deviation_pct == -20


def test_current_observation_excluded():
    history = [100] * 14

    result = calculate_baseline(0, history)

    assert result.expected == 100
    assert result.deviation_pct == -100
    assert history == [100] * 14


def test_zero_baseline():
    result = calculate_baseline(10, [0] * 14)

    assert result.expected == 0
    assert result.stddev == 0
    assert result.deviation_pct is None
    assert result.z_score is None


def test_custom_window():
    result = calculate_baseline(40, [10, 20, 30], window=3)

    assert result.expected == 20
    assert result.stddev == 10
    assert result.deviation_pct == 100
    assert result.z_score == 2


@pytest.mark.parametrize("window", [-1, 0, 1])
def test_invalid_window(window):
    with pytest.raises(ValueError):
        calculate_baseline(100, [100] * 14, window)


@pytest.mark.parametrize(
    "actual",
    [-100, float("nan"), float("inf"), float("-inf")],
)
def test_invalid_actual(actual):
    with pytest.raises(ValueError):
        calculate_baseline(actual, [100] * 14)


@pytest.mark.parametrize(
    "value",
    [-100, float("nan"), float("inf"), float("-inf")],
)
def test_invalid_history(value):
    history = [100] * 13 + [value]

    with pytest.raises(ValueError):
        calculate_baseline(100, history)
