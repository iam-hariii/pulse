"""Unit tests for Shapley revenue decomposition."""

import pytest

from pulse.intelligence.decomposition import (
    RevenueSnapshot,
    decompose_revenue,
)


@pytest.fixture
def expected():
    return RevenueSnapshot(1000, 100, 10000)


def test_unchanged_revenue(expected):
    result = decompose_revenue(expected, expected)

    assert result.revenue_change == 0
    assert result.traffic_impact == 0
    assert result.purchase_rate_impact == 0
    assert result.purchase_value_impact == 0
    assert result.primary_driver == "none"


def test_traffic_decline(expected):
    actual = RevenueSnapshot(500, 50, 5000)
    result = decompose_revenue(actual, expected)

    assert result.traffic_impact == pytest.approx(-5000)
    assert result.purchase_rate_impact == pytest.approx(0)
    assert result.purchase_value_impact == pytest.approx(0)
    assert result.primary_driver == "traffic"


def test_purchase_rate_decline(expected):
    actual = RevenueSnapshot(1000, 50, 5000)
    result = decompose_revenue(actual, expected)

    assert result.traffic_impact == pytest.approx(0)
    assert result.purchase_rate_impact == pytest.approx(-5000)
    assert result.purchase_value_impact == pytest.approx(0)
    assert result.primary_driver == "purchase_rate"


def test_purchase_value_decline(expected):
    actual = RevenueSnapshot(1000, 100, 5000)
    result = decompose_revenue(actual, expected)

    assert result.traffic_impact == pytest.approx(0)
    assert result.purchase_rate_impact == pytest.approx(0)
    assert result.purchase_value_impact == pytest.approx(-5000)
    assert result.primary_driver == "purchase_value"


def test_multiple_driver_interactions(expected):
    actual = RevenueSnapshot(500, 25, 1250)
    result = decompose_revenue(actual, expected)

    assert result.revenue_change == -8750

    assert result.traffic_impact == pytest.approx(-8750 / 3)
    assert result.purchase_rate_impact == pytest.approx(-8750 / 3)
    assert result.purchase_value_impact == pytest.approx(-8750 / 3)

    assert result.reconciliation_error == pytest.approx(0)


def test_revenue_growth(expected):
    actual = RevenueSnapshot(2000, 200, 20000)
    result = decompose_revenue(actual, expected)

    assert result.revenue_change == 10000
    assert result.traffic_impact == pytest.approx(10000)
    assert result.primary_driver == "none"


def test_zero_sessions(expected):
    actual = RevenueSnapshot(0, 0, 0)
    result = decompose_revenue(actual, expected)

    assert result.traffic_impact == pytest.approx(-10000)
    assert result.purchase_rate_impact == pytest.approx(0)
    assert result.purchase_value_impact == pytest.approx(0)
    assert result.primary_driver == "traffic"


def test_zero_purchases(expected):
    actual = RevenueSnapshot(1000, 0, 0)
    result = decompose_revenue(actual, expected)

    assert result.purchase_rate_impact == pytest.approx(-10000)
    assert result.primary_driver == "purchase_rate"


def test_zero_purchase_value(expected):
    actual = RevenueSnapshot(1000, 100, 0)
    result = decompose_revenue(actual, expected)

    assert result.purchase_value_impact == pytest.approx(-10000)
    assert result.primary_driver == "purchase_value"


def test_zero_expected_revenue():
    expected = RevenueSnapshot(1000, 100, 0)
    actual = RevenueSnapshot(1000, 100, 5000)

    result = decompose_revenue(actual, expected)

    assert result.revenue_change == 5000
    assert result.purchase_value_impact == pytest.approx(5000)
    assert result.primary_driver == "none"


@pytest.mark.parametrize(
    "sessions,purchases,revenue",
    [
        (800, 80, 8000),
        (1200, 90, 7000),
        (1500, 200, 25000),
        (100, 5, 100),
        (1000, 0, 0),
        (0, 0, 0),
        (1000, 100, 0),
        (2000, 50, 3000),
    ],
)
def test_financial_reconciliation(expected, sessions, purchases, revenue):
    actual = RevenueSnapshot(sessions, purchases, revenue)
    result = decompose_revenue(actual, expected)

    total = result.traffic_impact + result.purchase_rate_impact + result.purchase_value_impact

    assert total == pytest.approx(result.revenue_change)
    assert abs(result.reconciliation_error) < 1e-6
    assert result.expected_revenue == expected.revenue
    assert result.actual_revenue == actual.revenue


@pytest.mark.parametrize(
    "sessions,purchases,revenue",
    [
        (-1, 100, 10000),
        (1000, -1, 10000),
        (1000, 100, -1),
        (float("nan"), 100, 10000),
        (1000, float("inf"), 10000),
        (1000, 100, float("-inf")),
        (0, 100, 10000),
        (1000, 0, 10000),
    ],
)
def test_invalid_snapshot(sessions, purchases, revenue):
    with pytest.raises(ValueError):
        RevenueSnapshot(sessions, purchases, revenue)


@pytest.mark.parametrize(
    "sessions,purchases,revenue",
    [
        (0, 0, 0),
        (1000, 0, 0),
    ],
)
def test_invalid_expected_baseline(sessions, purchases, revenue):
    actual = RevenueSnapshot(1000, 100, 10000)
    expected = RevenueSnapshot(sessions, purchases, revenue)

    with pytest.raises(ValueError):
        decompose_revenue(actual, expected)


def test_offsetting_business_drivers(expected):
    actual = RevenueSnapshot(2000, 50, 5000)
    result = decompose_revenue(actual, expected)

    assert result.traffic_impact > 0
    assert result.purchase_rate_impact < 0
    assert result.primary_driver == "purchase_rate"
    assert result.revenue_change == -5000
    assert result.reconciliation_error == pytest.approx(0)
