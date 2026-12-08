"""Configuration for reproducible business simulations."""

from pydantic import BaseModel, ConfigDict, Field


class SimulationConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    seed: int = 42
    sessions: int = Field(default=1000, gt=0)
    tenant_count: int = Field(default=3, gt=0)

    cart_probability: float = Field(default=0.40, ge=0, le=1)
    checkout_probability: float = Field(default=0.65, ge=0, le=1)
    payment_failure_probability: float = Field(default=0.03, ge=0, le=1)

    incident_enabled: bool = False
    incident_region: str = "IN"
    incident_failure_probability: float = Field(default=0.45, ge=0, le=1)

    normal_latency_ms: float = Field(default=150, ge=0)
    incident_latency_ms: float = Field(default=2500, ge=0)
