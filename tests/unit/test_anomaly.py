"""Unit tests for revenue anomaly detection."""

import pytest

from pulse.intelligence.anomaly import (
    LEGACY_POLICY,
    DetectionPolicy,
    Severity,
    detect_anomaly,
)


def test_normal_revenue():
    result = detect_anomaly(950, 1000, 200, 14)
    assert result.severity == Severity.NORMAL
    assert result.revenue_gap_usd == 50


def test_warning_anomaly():
    result = detect_anomaly(650, 1000, 200, 14)
    assert result.severity == Severity.WARNING
    assert result.revenue_gap_usd == 350
    assert result.deviation_pct == -35
    assert result.z_score == -1.75


def test_critical_anomaly():
    result = detect_anomaly(500, 1000, 200, 14)
    assert result.severity == Severity.CRITICAL
    assert result.revenue_gap_usd == 500
    assert result.z_score == -2.5


def test_positive_revenue_growth():
    result = detect_anomaly(1500, 1000, 200, 14)
    assert result.severity == Severity.NORMAL
    assert result.revenue_gap_usd == 0
    assert result.deviation_pct == 50


def test_warning_threshold_boundary():
    result = detect_anomaly(700, 1000, 200, 14)
    assert result.severity == Severity.WARNING


def test_critical_threshold_boundary():
    result = detect_anomaly(600, 1000, 200, 14)
    assert result.severity == Severity.CRITICAL


def test_small_decline_not_flagged():
    result = detect_anomaly(900, 1000, 20, 14)
    assert result.severity == Severity.NORMAL


def test_zero_actual_revenue():
    result = detect_anomaly(0, 1000, 200, 14)
    assert result.severity == Severity.CRITICAL
    assert result.revenue_gap_usd == 1000


@pytest.mark.parametrize(
    "actual,expected,stddev,days",
    [
        (500, 1000, 200, 13),
        (500, 0, 200, 14),
        (500, -1000, 200, 14),
        (500, 1000, 0, 14),
        (500, 1000, -200, 14),
        (-500, 1000, 200, 14),
        (float("nan"), 1000, 200, 14),
        (500, float("nan"), 200, 14),
        (500, 1000, float("nan"), 14),
        (float("inf"), 1000, 200, 14),
    ],
)
def test_invalid_baseline_data(actual, expected, stddev, days):
    result = detect_anomaly(actual, expected, stddev, days)

    assert result.severity == Severity.INSUFFICIENT_DATA
    assert result.revenue_gap_usd == 0
    assert result.deviation_pct == 0
    assert result.z_score == 0


def test_calibrated_policy():
    result = detect_anomaly(650, 1000, 250, 14)
    assert result.severity == Severity.WARNING


def test_legacy_policy():
    result = detect_anomaly(650, 1000, 250, 14, LEGACY_POLICY)
    assert result.severity == Severity.NORMAL


def test_custom_decline_threshold():
    policy = DetectionPolicy(minimum_decline_pct=50)

    result = detect_anomaly(650, 1000, 200, 14, policy)

    assert result.severity == Severity.NORMAL


def test_custom_baseline_window():
    policy = DetectionPolicy(minimum_baseline_days=21)

    result = detect_anomaly(500, 1000, 200, 14, policy)

    assert result.severity == Severity.INSUFFICIENT_DATA


@pytest.mark.parametrize(
    "kwargs",
    [
        {"warning_z": 0},
        {"warning_z": -3},
        {"critical_z": -1},
        {"warning_z": float("nan")},
        {"critical_z": float("-inf")},
        {"minimum_decline_pct": 0},
        {"minimum_decline_pct": 101},
        {"minimum_baseline_days": 1},
    ],
)
def test_invalid_detection_policy(kwargs):
    with pytest.raises(ValueError):
        DetectionPolicy(**kwargs)
