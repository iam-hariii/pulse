"""Provider-independent execution telemetry for Pulse LLM operations."""

from abc import ABC, abstractmethod
from enum import StrEnum

import structlog
from pydantic import Field, model_validator

from pulse.agents.provider import (
    FinishReason,
    ProviderModel,
    ProviderName,
    TokenUsage,
)


class ExecutionStatus(StrEnum):
    """Normalized execution outcomes."""

    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class ExecutionErrorCategory(StrEnum):
    """Sanitized execution failure classifications."""

    CONFIGURATION = "configuration"
    AUTHENTICATION = "authentication"
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    UNAVAILABLE = "unavailable"
    INVALID_RESPONSE = "invalid_response"
    CANCELLED = "cancelled"
    INTERNAL = "internal"


class ExecutionTelemetry(ProviderModel):
    """Immutable operational metadata for one logical LLM request."""

    request_id: str = Field(min_length=1)
    provider: ProviderName
    model: str = Field(min_length=1)

    status: ExecutionStatus

    duration_ms: float = Field(ge=0)
    queue_duration_ms: float = Field(default=0.0, ge=0)
    provider_duration_ms: float = Field(default=0.0, ge=0)
    retry_delay_ms: float = Field(default=0.0, ge=0)

    attempt_count: int = Field(ge=0)
    retry_count: int = Field(ge=0)

    timeout_budget_ms: float = Field(gt=0)

    finish_reason: FinishReason | None = None
    usage: TokenUsage | None = None

    error_category: ExecutionErrorCategory | None = None

    @model_validator(mode="after")
    def validate_execution(self):
        expected_retries = max(self.attempt_count - 1, 0)

        if self.retry_count != expected_retries:
            raise ValueError("Retry count does not reconcile")

        if self.attempt_count == 0:
            if self.provider_duration_ms > 0:
                raise ValueError("Provider duration requires a provider attempt")

            if self.retry_delay_ms > 0:
                raise ValueError("Retry delay requires a provider attempt")

        measured_duration = self.queue_duration_ms + self.provider_duration_ms + self.retry_delay_ms

        if measured_duration > self.duration_ms + 1.0:
            raise ValueError("Execution durations do not reconcile")

        if self.status == ExecutionStatus.SUCCESS:
            if self.attempt_count < 1:
                raise ValueError("Successful execution requires an attempt")

            if self.error_category is not None:
                raise ValueError("Successful execution cannot contain an error")

            if self.finish_reason is None:
                raise ValueError("Successful execution requires a finish reason")

        else:
            if self.error_category is None:
                raise ValueError("Unsuccessful execution requires an error category")

            if self.finish_reason is not None:
                raise ValueError("Unsuccessful execution cannot contain a finish reason")

            if self.usage is not None:
                raise ValueError("Unsuccessful execution cannot contain final response usage")

        if (
            self.status == ExecutionStatus.TIMEOUT
            and self.error_category != ExecutionErrorCategory.TIMEOUT
        ):
            raise ValueError("Timeout classification mismatch")

        if (
            self.status == ExecutionStatus.CANCELLED
            and self.error_category != ExecutionErrorCategory.CANCELLED
        ):
            raise ValueError("Cancellation classification mismatch")

        if self.status == ExecutionStatus.FAILED and self.error_category in (
            ExecutionErrorCategory.TIMEOUT,
            ExecutionErrorCategory.CANCELLED,
        ):
            raise ValueError("Failure classification mismatch")

        return self

    @property
    def deadline_exceeded(self) -> bool:
        """Indicate whether execution exceeded its configured budget."""

        return self.duration_ms > self.timeout_budget_ms


class TelemetrySink(ABC):
    """Destination for sanitized execution telemetry."""

    @abstractmethod
    def emit(self, event: ExecutionTelemetry) -> None:
        """Record a validated execution event."""

        raise NotImplementedError


class NoOpTelemetrySink(TelemetrySink):
    """Discard telemetry when observability is disabled."""

    def emit(self, event: ExecutionTelemetry) -> None:
        """Intentionally discard the execution event."""

        return


class InMemoryTelemetrySink(TelemetrySink):
    """Bounded in-memory telemetry collection for offline testing."""

    def __init__(self, max_events: int = 1000) -> None:
        if (
            isinstance(max_events, bool)
            or not isinstance(max_events, int)
            or not 1 <= max_events <= 100000
        ):
            raise ValueError("Maximum telemetry events must be between 1 and 100000")

        self._max_events = max_events
        self._events: list[ExecutionTelemetry] = []
        self._dropped_events = 0

    @property
    def events(self) -> tuple[ExecutionTelemetry, ...]:
        """Return an immutable snapshot of collected events."""

        return tuple(self._events)

    @property
    def dropped_events(self) -> int:
        """Return the number of evicted events."""

        return self._dropped_events

    def emit(self, event: ExecutionTelemetry) -> None:
        """Store an event while enforcing the collection limit."""

        if len(self._events) >= self._max_events:
            self._events.pop(0)
            self._dropped_events += 1

        self._events.append(event)

    def clear(self) -> None:
        """Reset collected telemetry and eviction counters."""

        self._events.clear()
        self._dropped_events = 0


class StructlogTelemetrySink(TelemetrySink):
    """Emit execution metadata through structured logging."""

    def __init__(self) -> None:
        self._logger = structlog.get_logger("pulse.agents.execution")

    def emit(self, event: ExecutionTelemetry) -> None:
        """Log execution metadata without prompts or response content."""

        payload = event.model_dump(mode="json")
        payload["deadline_exceeded"] = event.deadline_exceeded

        if event.status == ExecutionStatus.SUCCESS or event.status == ExecutionStatus.CANCELLED:
            self._logger.info("llm_execution", **payload)

        else:
            self._logger.warning("llm_execution", **payload)
