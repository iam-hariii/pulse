"""Deterministic tests for Pulse provider retry policies."""

import asyncio
import math
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from pulse.agents.config import LLMSettings
from pulse.agents.provider import (
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderError,
    ProviderName,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from pulse.agents.retry import (
    RetryPolicy,
    calculate_backoff_ceiling,
    calculate_retry_delay,
    retry_fits_deadline,
    should_retry,
)

# ============================================================
# 1. Retry policy configuration
# ============================================================


def test_default_retry_policy():
    policy = RetryPolicy()

    assert policy.max_retries == 2
    assert policy.base_delay_seconds == 1.0
    assert policy.max_delay_seconds == 30.0
    assert policy.jitter_enabled is True
    assert policy.max_attempts == 3


@pytest.mark.parametrize("max_retries", range(6))
def test_maximum_attempts(max_retries):
    policy = RetryPolicy(max_retries=max_retries)

    assert policy.max_attempts == max_retries + 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_retries", -1),
        ("max_retries", 6),
        ("max_retries", 1.5),
        ("base_delay_seconds", 0),
        ("base_delay_seconds", -1),
        ("base_delay_seconds", 30.1),
        ("base_delay_seconds", math.nan),
        ("base_delay_seconds", math.inf),
        ("base_delay_seconds", -math.inf),
        ("max_delay_seconds", 0),
        ("max_delay_seconds", -1),
        ("max_delay_seconds", 300.1),
        ("max_delay_seconds", math.nan),
        ("max_delay_seconds", math.inf),
        ("max_delay_seconds", -math.inf),
        ("jitter_enabled", "invalid"),
    ],
)
def test_invalid_retry_policy(field, value):
    with pytest.raises(ValidationError):
        RetryPolicy(**{field: value})


def test_retry_policy_upper_boundaries():
    policy = RetryPolicy(
        max_retries=5,
        base_delay_seconds=30.0,
        max_delay_seconds=300.0,
    )

    assert policy.max_attempts == 6
    assert policy.base_delay_seconds == 30.0
    assert policy.max_delay_seconds == 300.0


def test_retry_policy_immutable():
    policy = RetryPolicy()

    with pytest.raises(ValidationError):
        policy.max_retries = 4


def test_retry_policy_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        RetryPolicy(unknown_field=True)


def test_retry_policy_json_round_trip():
    policy = RetryPolicy(
        max_retries=4,
        base_delay_seconds=2.5,
        max_delay_seconds=15.0,
        jitter_enabled=False,
    )

    restored = RetryPolicy.model_validate_json(policy.model_dump_json())

    assert restored == policy


def test_retry_policy_from_settings():
    settings = LLMSettings(
        _env_file=None,
        provider=ProviderName.MOCK,
        max_retries=4,
        retry_base_delay_seconds=2.5,
    )

    policy = RetryPolicy.from_settings(settings)

    assert policy.max_retries == 4
    assert policy.base_delay_seconds == 2.5
    assert policy.max_delay_seconds == 30.0
    assert policy.jitter_enabled is True
    assert policy.max_attempts == 5


# ============================================================
# 2. Failure classification and retry eligibility
# ============================================================


def make_error(error_type):
    return error_type(
        "Simulated provider failure",
        provider=ProviderName.MOCK,
        request_id="retry-test",
    )


@pytest.mark.parametrize(
    "error_type",
    [
        ProviderTimeoutError,
        ProviderRateLimitError,
        ProviderUnavailableError,
    ],
)
def test_retryable_provider_errors(error_type):
    policy = RetryPolicy(max_retries=2)

    assert should_retry(make_error(error_type), 1, policy) is True


@pytest.mark.parametrize(
    "error_type",
    [
        ProviderError,
        ProviderConfigurationError,
        ProviderAuthenticationError,
        ProviderResponseError,
    ],
)
def test_non_retryable_provider_errors(error_type):
    policy = RetryPolicy(max_retries=2)

    assert should_retry(make_error(error_type), 1, policy) is False


@pytest.mark.parametrize(
    "error_type",
    [
        RuntimeError,
        ValueError,
        TimeoutError,
        ConnectionError,
        asyncio.CancelledError,
    ],
)
def test_non_provider_errors_are_not_retried(error_type):
    assert (
        should_retry(
            error_type("Unexpected failure"),
            1,
            RetryPolicy(),
        )
        is False
    )


@pytest.mark.parametrize("attempts_completed", [0, -1, -10])
def test_invalid_completed_attempts(attempts_completed):
    with pytest.raises(
        ValueError,
        match="Completed attempts must be at least one",
    ):
        should_retry(
            make_error(ProviderTimeoutError),
            attempts_completed,
            RetryPolicy(),
        )


@pytest.mark.parametrize("max_retries", range(6))
def test_retry_budget_exhaustion(max_retries):
    policy = RetryPolicy(max_retries=max_retries)
    error = make_error(ProviderUnavailableError)

    for attempt in range(1, policy.max_attempts):
        assert should_retry(error, attempt, policy) is True

    assert (
        should_retry(
            error,
            policy.max_attempts,
            policy,
        )
        is False
    )

    assert (
        should_retry(
            error,
            policy.max_attempts + 1,
            policy,
        )
        is False
    )


def test_zero_retry_policy():
    policy = RetryPolicy(max_retries=0)

    assert policy.max_attempts == 1
    assert (
        should_retry(
            make_error(ProviderRateLimitError),
            1,
            policy,
        )
        is False
    )


# ============================================================
# 3. Bounded exponential backoff
# ============================================================


@pytest.mark.parametrize(
    ("retry_number", "expected"),
    [
        (1, 1.0),
        (2, 2.0),
        (3, 4.0),
        (4, 8.0),
        (5, 16.0),
    ],
)
def test_exponential_backoff(retry_number, expected):
    policy = RetryPolicy(
        max_retries=5,
        base_delay_seconds=1.0,
        max_delay_seconds=30.0,
    )

    assert calculate_backoff_ceiling(retry_number, policy) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("retry_number", "expected"),
    [
        (1, 2.0),
        (2, 4.0),
        (3, 5.0),
        (4, 5.0),
        (5, 5.0),
    ],
)
def test_backoff_ceiling_cap(retry_number, expected):
    policy = RetryPolicy(
        max_retries=5,
        base_delay_seconds=2.0,
        max_delay_seconds=5.0,
    )

    assert calculate_backoff_ceiling(retry_number, policy) == pytest.approx(expected)


def test_backoff_cap_below_base_delay():
    policy = RetryPolicy(
        base_delay_seconds=5.0,
        max_delay_seconds=2.0,
    )

    assert calculate_backoff_ceiling(1, policy) == 2.0


def test_fractional_backoff():
    policy = RetryPolicy(
        max_retries=5,
        base_delay_seconds=0.25,
    )

    assert calculate_backoff_ceiling(1, policy) == 0.25
    assert calculate_backoff_ceiling(5, policy) == 4.0


@pytest.mark.parametrize("retry_number", [0, -1, -5])
def test_invalid_retry_number(retry_number):
    with pytest.raises(
        ValueError,
        match="Retry number must be at least one",
    ):
        calculate_backoff_ceiling(retry_number, RetryPolicy())


@pytest.mark.parametrize("retry_number", [3, 4, 100])
def test_retry_number_exceeds_budget(retry_number):
    with pytest.raises(
        ValueError,
        match="Retry number exceeds the configured retry budget",
    ):
        calculate_backoff_ceiling(
            retry_number,
            RetryPolicy(max_retries=2),
        )


def test_backoff_rejected_when_retries_disabled():
    with pytest.raises(
        ValueError,
        match="Retry number exceeds the configured retry budget",
    ):
        calculate_backoff_ceiling(
            1,
            RetryPolicy(max_retries=0),
        )


def test_backoff_monotonic_and_bounded():
    policy = RetryPolicy(
        max_retries=5,
        base_delay_seconds=3.0,
        max_delay_seconds=10.0,
    )

    delays = [calculate_backoff_ceiling(number, policy) for number in range(1, 6)]

    assert delays == sorted(delays)
    assert all(0 < delay <= policy.max_delay_seconds for delay in delays)


# ============================================================
# 4. Full jitter and deterministic randomness
# ============================================================


def test_retry_delay_without_jitter():
    policy = RetryPolicy(
        max_retries=5,
        jitter_enabled=False,
    )

    random_source = Mock(side_effect=AssertionError("Random source must not be invoked"))

    assert (
        calculate_retry_delay(
            3,
            policy,
            random_source=random_source,
        )
        == 4.0
    )

    random_source.assert_not_called()


@pytest.mark.parametrize("fraction", [0.0, 0.25, 0.5, 0.75, 1.0])
def test_full_jitter_boundaries(fraction):
    policy = RetryPolicy(max_retries=5)

    random_source = Mock(side_effect=lambda low, high: low + fraction * (high - low))

    delay = calculate_retry_delay(
        3,
        policy,
        random_source=random_source,
    )

    assert delay == pytest.approx(4.0 * fraction)
    random_source.assert_called_once_with(0.0, 4.0)


def test_default_random_source(monkeypatch):
    random_source = Mock(return_value=0.75)

    monkeypatch.setattr(
        "pulse.agents.retry.random.uniform",
        random_source,
    )

    delay = calculate_retry_delay(
        2,
        RetryPolicy(),
    )

    assert delay == 0.75
    random_source.assert_called_once_with(0.0, 2.0)


@pytest.mark.parametrize(
    "invalid_delay",
    [math.nan, math.inf, -math.inf],
)
def test_non_finite_jitter_rejected(invalid_delay):
    with pytest.raises(
        ValueError,
        match="Retry delay must be finite",
    ):
        calculate_retry_delay(
            1,
            RetryPolicy(),
            random_source=lambda low, high: invalid_delay,
        )


@pytest.mark.parametrize(
    "invalid_delay",
    [-0.01, 1.01, 100.0],
)
def test_out_of_range_jitter_rejected(invalid_delay):
    with pytest.raises(
        ValueError,
        match="Retry delay is outside the permitted range",
    ):
        calculate_retry_delay(
            1,
            RetryPolicy(),
            random_source=lambda low, high: invalid_delay,
        )


def test_jitter_respects_configured_cap():
    policy = RetryPolicy(
        max_retries=5,
        base_delay_seconds=10.0,
        max_delay_seconds=12.0,
    )

    random_source = Mock(return_value=6.0)

    delay = calculate_retry_delay(
        5,
        policy,
        random_source=random_source,
    )

    assert delay == 6.0
    random_source.assert_called_once_with(0.0, 12.0)


def test_invalid_retry_number_does_not_invoke_randomness():
    random_source = Mock()

    with pytest.raises(ValueError):
        calculate_retry_delay(
            0,
            RetryPolicy(),
            random_source=random_source,
        )

    random_source.assert_not_called()


def test_retry_delay_deterministic_with_injected_randomness():
    policy = RetryPolicy(max_retries=5)

    def midpoint(low, high):
        return (low + high) / 2

    first = [
        calculate_retry_delay(
            number,
            policy,
            random_source=midpoint,
        )
        for number in range(1, 6)
    ]

    second = [
        calculate_retry_delay(
            number,
            policy,
            random_source=midpoint,
        )
        for number in range(1, 6)
    ]

    assert first == second
    assert first == [0.5, 1.0, 2.0, 4.0, 8.0]


# ============================================================
# 5. Deadline-aware retry eligibility
# ============================================================


@pytest.mark.parametrize(
    ("delay", "remaining", "expected"),
    [
        (0.0, 1.0, True),
        (0.5, 1.0, True),
        (0.999, 1.0, True),
        (1.0, 1.0, False),
        (1.001, 1.0, False),
        (5.0, 1.0, False),
        (0.0, 0.0, False),
        (0.0, -1.0, False),
        (1.0, 0.0, False),
        (1.0, -1.0, False),
    ],
)
def test_retry_deadline_boundaries(delay, remaining, expected):
    assert retry_fits_deadline(delay, remaining) is expected


@pytest.mark.parametrize(
    "delay",
    [math.nan, math.inf, -math.inf],
)
def test_non_finite_deadline_delay(delay):
    with pytest.raises(
        ValueError,
        match="Retry delay must be finite",
    ):
        retry_fits_deadline(delay, 10.0)


@pytest.mark.parametrize(
    "remaining",
    [math.nan, math.inf, -math.inf],
)
def test_non_finite_remaining_deadline(remaining):
    with pytest.raises(
        ValueError,
        match="Remaining deadline must be finite",
    ):
        retry_fits_deadline(1.0, remaining)


@pytest.mark.parametrize("delay", [-0.01, -1.0, -100.0])
def test_negative_deadline_delay(delay):
    with pytest.raises(
        ValueError,
        match="Retry delay cannot be negative",
    ):
        retry_fits_deadline(delay, 10.0)


def test_deadline_exact_boundary():
    assert retry_fits_deadline(2.0, 2.0) is False

    assert (
        retry_fits_deadline(
            math.nextafter(2.0, 0.0),
            2.0,
        )
        is True
    )


# ============================================================
# 6. Combined retry policy behavior
# ============================================================


def test_retryable_failure_with_sufficient_deadline():
    policy = RetryPolicy(
        max_retries=2,
        jitter_enabled=False,
    )

    error = make_error(ProviderRateLimitError)

    assert should_retry(error, 1, policy)

    delay = calculate_retry_delay(1, policy)

    assert delay == 1.0
    assert retry_fits_deadline(delay, 5.0)


def test_retryable_failure_with_insufficient_deadline():
    policy = RetryPolicy(
        max_retries=2,
        jitter_enabled=False,
    )

    error = make_error(ProviderUnavailableError)

    assert should_retry(error, 1, policy)

    delay = calculate_retry_delay(1, policy)

    assert not retry_fits_deadline(delay, 0.5)


def test_retry_policy_complete_budget_lifecycle():
    policy = RetryPolicy(
        max_retries=3,
        base_delay_seconds=1.0,
        jitter_enabled=False,
    )

    error = make_error(ProviderTimeoutError)

    remaining_seconds = 20.0
    delays = []

    for attempt in range(1, policy.max_attempts):
        assert should_retry(error, attempt, policy)

        delay = calculate_retry_delay(attempt, policy)

        assert retry_fits_deadline(delay, remaining_seconds)

        remaining_seconds -= delay
        delays.append(delay)

    assert delays == [1.0, 2.0, 4.0]
    assert sum(delays) == 7.0
    assert remaining_seconds == 13.0

    assert not should_retry(
        error,
        policy.max_attempts,
        policy,
    )
