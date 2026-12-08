import pytest
from pydantic import ValidationError

from pulse.common.events import BusinessEvent, Channel, EventType


def sample_event(**overrides):
    data = {
        "event_type": EventType.PAYMENT_SUCCESS,
        "tenant_id": "tenant-001",
        "customer_id": "customer-001",
        "session_id": "session-001",
        "channel": Channel.WEB,
        "region": "IN",
        "amount_minor": 149900,
    }

    data.update(overrides)
    return BusinessEvent(**data)


def test_valid_event():
    event = sample_event()
    assert event.amount_minor == 149900
    assert event.currency == "INR"


def test_unique_event_ids():
    assert sample_event().event_id != sample_event().event_id


def test_negative_amount_rejected():
    with pytest.raises(ValidationError):
        sample_event(amount_minor=-100)


def test_negative_latency_rejected():
    with pytest.raises(ValidationError):
        sample_event(latency_ms=-10)


def test_unknown_field_rejected():
    with pytest.raises(ValidationError):
        sample_event(unknown_field="invalid")


def test_event_is_immutable():
    event = sample_event()

    with pytest.raises(ValidationError):
        event.amount_minor = 500


def test_json_serialization():
    event = sample_event()
    restored = BusinessEvent.model_validate_json(event.model_dump_json())

    assert restored == event


def test_invalid_currency_rejected():
    with pytest.raises(ValidationError):
        sample_event(currency="invalid")
