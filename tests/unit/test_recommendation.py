"""Unit tests for business response recommendations."""

from dataclasses import FrozenInstanceError

import pytest

from pulse.intelligence.priority import BusinessPriority, Priority
from pulse.intelligence.recommendation import (
    ActionRecommendation,
    generate_recommendation,
)
from pulse.intelligence.root_cause import RootCauseSignal


def make_priority(priority: Priority) -> BusinessPriority:
    return BusinessPriority(
        priority=priority,
        recommended_action="Investigate",
    )


def make_signal(
    cause: str = "payment_progression_weakness",
    metric: str = "payment_info_events/checkouts",
    actual: float = 0.1653,
    expected: float = 0.3550,
    deviation_pct: float = -53.43,
) -> RootCauseSignal:
    return RootCauseSignal(
        cause=cause,
        metric=metric,
        actual=actual,
        expected=expected,
        deviation_pct=deviation_pct,
        recommendation="Investigate supporting telemetry.",
    )


@pytest.mark.parametrize(
    ("cause", "owner", "metric"),
    [
        (
            "traffic_decline",
            "Growth and Marketing",
            "sessions",
        ),
        (
            "product_engagement_weakness",
            "Product and UX",
            "product_views/sessions",
        ),
        (
            "purchase_intent_weakness",
            "Merchandising",
            "add_to_cart/product_views",
        ),
        (
            "checkout_friction",
            "Checkout Engineering",
            "checkouts/add_to_cart",
        ),
        (
            "payment_progression_weakness",
            "Payments Engineering",
            "payment_info_events/checkouts",
        ),
        (
            "purchase_completion_weakness",
            "Transaction Engineering",
            "purchases/payment_info_events",
        ),
        (
            "purchase_value_decline",
            "Commercial Analytics",
            "revenue_per_purchase_event_usd",
        ),
    ],
)
def test_playbook_routing(cause, owner, metric):
    result = generate_recommendation(
        make_priority(Priority.P1),
        make_signal(cause=cause, metric=metric),
    )

    assert isinstance(result, ActionRecommendation)
    assert result.suspected_cause == cause
    assert result.owner == owner
    assert result.verification_metric == metric
    assert len(result.actions) == 3
    assert all(result.actions)
    assert result.requires_human_approval is True


@pytest.mark.parametrize(
    ("priority", "minutes"),
    [
        (Priority.P0, 15),
        (Priority.P1, 60),
        (Priority.P2, 1440),
        (Priority.P3, None),
        (Priority.UNASSESSED, None),
    ],
)
def test_response_targets(priority, minutes):
    result = generate_recommendation(
        make_priority(priority),
        make_signal(),
    )

    assert result.priority == priority
    assert result.response_minutes == minutes


@pytest.mark.parametrize(
    ("priority", "escalation"),
    [
        (
            Priority.P0,
            "Notify incident lead and business leadership.",
        ),
        (
            Priority.P1,
            "Notify responsible team lead.",
        ),
        (
            Priority.P2,
            "Create an investigation task.",
        ),
        (
            Priority.P3,
            "Continue routine monitoring.",
        ),
        (
            Priority.UNASSESSED,
            "Validate data before escalation.",
        ),
    ],
)
def test_escalation_policies(priority, escalation):
    result = generate_recommendation(
        make_priority(priority),
    )

    assert result.escalation == escalation


@pytest.mark.parametrize("priority", list(Priority))
def test_human_approval_required(priority):
    result = generate_recommendation(
        make_priority(priority),
        make_signal(),
    )

    assert result.requires_human_approval is True


@pytest.mark.parametrize(
    "priority",
    [Priority.P0, Priority.P1, Priority.P2],
)
def test_missing_signal_fallback(priority):
    result = generate_recommendation(
        make_priority(priority),
    )

    assert result.suspected_cause == "undetermined"
    assert result.owner == "Business Operations"
    assert result.verification_metric == "revenue_usd"
    assert len(result.actions) == 3
    assert result.evidence == ("No supporting diagnostic signal available.")


def test_unknown_cause_fallback():
    result = generate_recommendation(
        make_priority(Priority.P1),
        make_signal(cause="unknown_business_issue"),
    )

    assert result.suspected_cause == "unknown_business_issue"
    assert result.owner == "Business Operations"
    assert result.verification_metric == "revenue_usd"
    assert len(result.actions) == 3


def test_normal_monitoring():
    result = generate_recommendation(
        make_priority(Priority.P3),
    )

    assert result.suspected_cause == "normal"
    assert result.owner == "Business Operations"
    assert result.response_minutes is None
    assert result.actions == ("Continue routine monitoring.",)
    assert result.verification_metric == "revenue_usd"
    assert result.evidence == ("No actionable revenue anomaly classified.")


def test_insufficient_data():
    result = generate_recommendation(
        make_priority(Priority.UNASSESSED),
    )

    assert result.suspected_cause == "insufficient_data"
    assert result.owner == "Business Operations"
    assert result.response_minutes is None
    assert result.verification_metric == "revenue_usd"
    assert result.evidence == ("Insufficient baseline data for assessment.")


def test_normal_priority_overrides_signal():
    result = generate_recommendation(
        make_priority(Priority.P3),
        make_signal(),
    )

    assert result.suspected_cause == "normal"
    assert result.owner == "Business Operations"


def test_unassessed_priority_overrides_signal():
    result = generate_recommendation(
        make_priority(Priority.UNASSESSED),
        make_signal(),
    )

    assert result.suspected_cause == "insufficient_data"
    assert result.owner == "Business Operations"


def test_evidence_formatting():
    result = generate_recommendation(
        make_priority(Priority.P0),
        make_signal(),
    )

    assert result.evidence == (
        "payment_info_events/checkouts: actual=0.1653, expected=0.3550, deviation=-53.43%."
    )


def test_payment_investigation_actions():
    result = generate_recommendation(
        make_priority(Priority.P0),
        make_signal(),
    )

    assert result.actions == (
        "Investigate payment form errors.",
        "Review available payment gateway telemetry.",
        "Validate payment progression instrumentation.",
    )


def test_recommendation_is_immutable():
    result = generate_recommendation(
        make_priority(Priority.P0),
        make_signal(),
    )

    with pytest.raises(FrozenInstanceError):
        result.owner = "Another Team"


def test_recommendation_is_deterministic():
    priority = make_priority(Priority.P0)
    signal = make_signal()

    first = generate_recommendation(priority, signal)
    second = generate_recommendation(priority, signal)

    assert first == second
