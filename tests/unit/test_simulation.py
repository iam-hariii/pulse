"""Automated tests for the Pulse transaction simulator."""

from collections import Counter

from pulse.simulation.config import SimulationConfig
from pulse.simulation.generator import BusinessEventGenerator


def generate_events(**kwargs):
    config = SimulationConfig(**kwargs)
    return list(BusinessEventGenerator(config).generate())


def count_events(events):
    return Counter(event.event_type.value for event in events)


def test_simulator_generates_events():
    events = generate_events(sessions=100)
    assert len(events) >= 100


def test_session_count():
    events = generate_events(sessions=100)
    counts = count_events(events)

    assert counts["product_view"] == 100


def test_unique_event_ids():
    events = generate_events(sessions=500)
    ids = [event.event_id for event in events]

    assert len(ids) == len(set(ids))


def test_reproducible_event_ids():
    first = generate_events(sessions=100, seed=42)
    second = generate_events(sessions=100, seed=42)

    assert [e.event_id for e in first] == [e.event_id for e in second]


def test_different_seeds():
    first = generate_events(sessions=100, seed=42)
    second = generate_events(sessions=100, seed=99)

    assert first[0].event_id != second[0].event_id


def test_conversion_funnel_consistency():
    events = generate_events(sessions=1000)
    counts = count_events(events)

    assert counts["product_view"] >= counts["add_to_cart"] >= counts["checkout_started"]

    assert counts["checkout_started"] == (counts["payment_success"] + counts["payment_failed"])


def test_incident_increases_payment_failures():
    baseline = generate_events(
        sessions=10000,
        seed=42,
        incident_enabled=False,
    )

    incident = generate_events(
        sessions=10000,
        seed=42,
        incident_enabled=True,
    )

    assert count_events(incident)["payment_failed"] > (count_events(baseline)["payment_failed"])


def test_incident_reduces_revenue():
    baseline = generate_events(
        sessions=10000,
        seed=42,
        incident_enabled=False,
    )

    incident = generate_events(
        sessions=10000,
        seed=42,
        incident_enabled=True,
    )

    def revenue(events):
        return sum(
            event.amount_minor or 0
            for event in events
            if event.event_type.value == "payment_success"
        )

    assert revenue(incident) < revenue(baseline)
