import pytest

from pulse.intelligence.root_cause import (
    diagnose_root_causes,
    safe_ratio,
)


@pytest.fixture
def expected():
    return {
        "sessions": 1000.0,
        "product_views": 800.0,
        "add_to_cart": 400.0,
        "checkouts": 200.0,
        "payment_info_events": 100.0,
        "purchases": 80.0,
        "revenue_per_purchase_event_usd": 50.0,
    }


def test_healthy_business(expected):
    assert diagnose_root_causes(expected, expected) == []


@pytest.mark.parametrize(
    "numerator,denominator,result",
    [
        (100, 200, 0.5),
        (0, 100, 0.0),
        (100, 0, None),
        (100, -10, None),
        (-10, 100, None),
        (float("nan"), 100, None),
        (100, float("nan"), None),
        (float("inf"), 100, None),
        (100, float("inf"), None),
    ],
)
def test_safe_ratio(numerator, denominator, result):
    assert safe_ratio(numerator, denominator) == result


@pytest.mark.parametrize(
    "threshold",
    [0, -10, 101, float("nan"), float("inf")],
)
def test_invalid_threshold(expected, threshold):
    with pytest.raises(ValueError):
        diagnose_root_causes(expected, expected, threshold)


@pytest.mark.parametrize(
    "metric,cause",
    [
        ("sessions", "traffic_decline"),
        ("product_views", "product_engagement_weakness"),
        ("add_to_cart", "purchase_intent_weakness"),
        ("checkouts", "checkout_friction"),
        ("payment_info_events", "payment_progression_weakness"),
        ("purchases", "purchase_completion_weakness"),
        (
            "revenue_per_purchase_event_usd",
            "purchase_value_decline",
        ),
    ],
)
def test_individual_causes(expected, metric, cause):
    actual = expected.copy()
    actual[metric] *= 0.5

    signals = diagnose_root_causes(actual, expected)

    assert signals[0].cause == cause
    assert signals[0].deviation_pct == pytest.approx(-50)
    assert signals[0].recommendation


def test_proportional_traffic_decline(expected):
    actual = {key: value * 0.5 for key, value in expected.items()}
    actual["revenue_per_purchase_event_usd"] = 50.0

    signals = diagnose_root_causes(actual, expected)

    assert len(signals) == 1
    assert signals[0].cause == "traffic_decline"


def test_multiple_disruptions(expected):
    actual = expected.copy()
    actual["sessions"] = 700
    actual["payment_info_events"] = 30
    actual["purchases"] = 24

    signals = diagnose_root_causes(actual, expected)

    assert len(signals) == 2
    assert signals[0].cause == "payment_progression_weakness"
    assert signals[1].cause == "traffic_decline"


def test_missing_metrics():
    assert diagnose_root_causes({}, {}) == []


def test_zero_baseline(expected):
    baseline = expected.copy()
    baseline["sessions"] = 0

    signals = diagnose_root_causes(expected, baseline)

    assert not any(signal.cause == "traffic_decline" for signal in signals)


def test_custom_threshold(expected):
    actual = expected.copy()
    actual["sessions"] = 850

    assert diagnose_root_causes(actual, expected) == []

    signals = diagnose_root_causes(actual, expected, decline_threshold_pct=10)

    assert signals[0].cause == "traffic_decline"


def test_zero_payment_events(expected):
    actual = expected.copy()
    actual["payment_info_events"] = 0
    actual["purchases"] = 0

    signals = diagnose_root_causes(actual, expected)

    assert signals[0].cause == "payment_progression_weakness"
    assert signals[0].deviation_pct == -100
    assert not any(signal.cause == "purchase_completion_weakness" for signal in signals)
