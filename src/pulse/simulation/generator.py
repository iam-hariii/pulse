"""Reproducible customer journey and incident generator."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from random import Random
from uuid import UUID

from pulse.common.events import BusinessEvent, Channel, EventType
from pulse.simulation.config import SimulationConfig


class BusinessEventGenerator:
    """Generate correlated business events and controlled incidents."""

    def __init__(self, config: SimulationConfig):
        self.config = config

    def generate(self) -> Iterator[BusinessEvent]:
        rng = Random(self.config.seed)
        start = datetime(2026, 1, 1, tzinfo=UTC)

        for index in range(self.config.sessions):
            region = rng.choice(["IN", "US", "EU"])

            context = {
                "tenant_id": (f"tenant-{rng.randint(1, self.config.tenant_count):03d}"),
                "customer_id": f"customer-{rng.randint(1, 5000):05d}",
                "session_id": f"session-{index:08d}",
                "product_id": f"product-{rng.randint(1, 500):04d}",
                "channel": rng.choice(list(Channel)),
                "region": region,
                "currency": "INR",
            }

            timestamp = start + timedelta(seconds=index * 60)
            amount = rng.randint(500, 25000) * 100

            incident = self.config.incident_enabled and region == self.config.incident_region

            def emit(
                event_type: EventType,
                offset: int,
                *,
                _timestamp=timestamp,
                _context=context,
                **details,
            ) -> BusinessEvent:
                return BusinessEvent(
                    event_id=UUID(int=rng.getrandbits(128), version=4),
                    event_type=event_type,
                    timestamp=_timestamp + timedelta(seconds=offset),
                    **_context,
                    **details,
                )

            yield emit(EventType.PRODUCT_VIEW, 0)

            if rng.random() >= self.config.cart_probability:
                continue

            yield emit(EventType.ADD_TO_CART, 10)

            if rng.random() >= self.config.checkout_probability:
                continue

            order_id = f"order-{index:08d}"

            yield emit(
                EventType.CHECKOUT_STARTED,
                20,
                order_id=order_id,
                amount_minor=amount,
            )

            failure_probability = (
                self.config.incident_failure_probability
                if incident
                else self.config.payment_failure_probability
            )

            latency = self.config.incident_latency_ms if incident else self.config.normal_latency_ms

            latency *= rng.uniform(0.8, 1.2)

            failed = rng.random() < failure_probability

            yield emit(
                EventType.PAYMENT_FAILED if failed else EventType.PAYMENT_SUCCESS,
                30,
                order_id=order_id,
                amount_minor=amount,
                latency_ms=round(latency, 2),
                error_code="PAYMENT_GATEWAY_ERROR" if failed else None,
            )
