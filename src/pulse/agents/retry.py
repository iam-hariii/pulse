"""Bounded exponential backoff policies for Pulse LLM execution."""

import math
import random
from collections.abc import Callable

from pydantic import Field

from pulse.agents.config import LLMSettings
from pulse.agents.provider import ProviderError, ProviderModel


class RetryPolicy(ProviderModel):
    """Immutable retry configuration for provider execution."""

    max_retries: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    base_delay_seconds: float = Field(
        default=1.0,
        gt=0,
        le=30.0,
    )

    max_delay_seconds: float = Field(
        default=30.0,
        gt=0,
        le=300.0,
    )

    jitter_enabled: bool = True

    @property
    def max_attempts(self) -> int:
        """Maximum attempts including the initial request."""

        return self.max_retries + 1

    @classmethod
    def from_settings(
        cls,
        settings: LLMSettings,
    ) -> "RetryPolicy":
        """Construct a retry policy from runtime configuration."""

        return cls(
            max_retries=settings.max_retries,
            base_delay_seconds=settings.retry_base_delay_seconds,
        )


def should_retry(
    error: BaseException,
    attempts_completed: int,
    policy: RetryPolicy,
) -> bool:
    """Determine whether another provider attempt is permitted."""

    if attempts_completed < 1:
        raise ValueError("Completed attempts must be at least one")

    if attempts_completed >= policy.max_attempts:
        return False

    if not isinstance(error, ProviderError):
        return False

    return error.retryable


def calculate_backoff_ceiling(
    retry_number: int,
    policy: RetryPolicy,
) -> float:
    """Calculate the bounded exponential delay ceiling."""

    if retry_number < 1:
        raise ValueError("Retry number must be at least one")

    if retry_number > policy.max_retries:
        raise ValueError("Retry number exceeds the configured retry budget")

    exponential_delay = policy.base_delay_seconds * (2 ** (retry_number - 1))

    return min(
        exponential_delay,
        policy.max_delay_seconds,
    )


def calculate_retry_delay(
    retry_number: int,
    policy: RetryPolicy,
    *,
    random_source: Callable[[float, float], float] | None = None,
) -> float:
    """Calculate retry delay using optional full jitter."""

    ceiling = calculate_backoff_ceiling(
        retry_number,
        policy,
    )

    if not policy.jitter_enabled:
        return ceiling

    source = random.uniform if random_source is None else random_source

    delay = source(
        0.0,
        ceiling,
    )

    if not math.isfinite(delay):
        raise ValueError("Retry delay must be finite")

    if not 0.0 <= delay <= ceiling:
        raise ValueError("Retry delay is outside the permitted range")

    return delay


def retry_fits_deadline(
    delay_seconds: float,
    remaining_seconds: float,
) -> bool:
    """Determine whether a retry delay fits the remaining budget."""

    if not math.isfinite(delay_seconds):
        raise ValueError("Retry delay must be finite")

    if not math.isfinite(remaining_seconds):
        raise ValueError("Remaining deadline must be finite")

    if delay_seconds < 0:
        raise ValueError("Retry delay cannot be negative")

    if remaining_seconds <= 0:
        return False

    return delay_seconds < remaining_seconds
