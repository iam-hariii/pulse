"""Validated business event contracts for Pulse."""

from datetime import UTC, datetime
from enum import Enum
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class EventType(str, Enum):
    PRODUCT_VIEW = "product_view"
    ADD_TO_CART = "add_to_cart"
    CHECKOUT_STARTED = "checkout_started"
    PAYMENT_SUCCESS = "payment_success"
    PAYMENT_FAILED = "payment_failed"
    ORDER_CANCELLED = "order_cancelled"
    REFUND_ISSUED = "refund_issued"
    INVENTORY_OUTAGE = "inventory_outage"


class Channel(str, Enum):
    WEB = "web"
    MOBILE = "mobile"
    API = "api"


class BusinessEvent(BaseModel):
    """Canonical event shared across Pulse services."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
    )

    schema_version: str = "1.0"
    event_id: UUID = Field(default_factory=uuid4)

    event_type: EventType

    timestamp: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))

    tenant_id: str = Field(min_length=1)
    customer_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)

    product_id: str | None = None
    order_id: str | None = None

    channel: Channel
    region: str = Field(min_length=1)

    amount_minor: int = Field(default=0, ge=0)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")

    latency_ms: float = Field(default=0, ge=0)
    error_code: str | None = None
