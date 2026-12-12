"""Automated reliability tests for Pulse asynchronous LLM execution."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from pulse.agents.config import LLMSettings
from pulse.agents.executor import ReliableLLMProvider
from pulse.agents.provider import (
    FinishReason,
    GenerationConfig,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderError,
    ProviderName,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    TokenUsage,
)
from pulse.agents.retry import RetryPolicy
from pulse.agents.telemetry import (
    ExecutionErrorCategory,
    ExecutionStatus,
    InMemoryTelemetrySink,
    NoOpTelemetrySink,
)

# ============================================================
# 1. Deterministic provider test infrastructure
# ============================================================


class StubProvider(LLMProvider):
    """Controllable offline provider for executor testing."""

    def __init__(
        self,
        *,
        name=ProviderName.MOCK,
        model="pulse-mock-v1",
    ):
        self._name = name
        self._model = model
        self.requests = []
        self.handler = AsyncMock(side_effect=self.default_response)

    @property
    def name(self):
        return self._name

    @property
    def model(self):
        return self._model

    async def default_response(self, request):
        return make_response(
            request,
            provider=self.name,
            model=self.model,
        )

    async def generate(self, request):
        self.requests.append(request)
        return await self.handler(request)


def make_request(
    request_id="executor-test",
    timeout_seconds=5.0,
):
    return LLMRequest(
        request_id=request_id,
        system_prompt="Test system prompt",
        user_prompt="Test user prompt",
        generation=GenerationConfig(
            temperature=0.0,
            max_output_tokens=512,
            timeout_seconds=timeout_seconds,
            response_format="json",
        ),
    )


def make_response(
    request,
    *,
    provider=ProviderName.MOCK,
    model="pulse-mock-v1",
):
    return LLMResponse(
        request_id=request.request_id,
        provider=provider,
        model=model,
        content='{"status":"success"}',
        finish_reason=FinishReason.STOP,
        latency_ms=1.0,
        usage=TokenUsage(
            input_tokens=10,
            output_tokens=5,
            total_tokens=15,
        ),
    )


def make_executor(
    provider=None,
    *,
    max_retries=0,
    max_concurrent_requests=3,
    telemetry_sink=None,
):
    if provider is None:
        provider = StubProvider()

    return ReliableLLMProvider(
        provider,
        retry_policy=RetryPolicy(
            max_retries=max_retries,
            base_delay_seconds=0.001,
            jitter_enabled=False,
        ),
        max_concurrent_requests=max_concurrent_requests,
        telemetry_sink=telemetry_sink,
    )


# ============================================================
# 2. Constructor and configuration contracts
# ============================================================


def test_default_executor_configuration():
    provider = StubProvider()
    executor = ReliableLLMProvider(provider)

    assert executor.name == ProviderName.MOCK
    assert executor.model == "pulse-mock-v1"
    assert executor.retry_policy == RetryPolicy()
    assert executor.max_concurrent_requests == 3
    assert executor.telemetry_failures == 0
    assert isinstance(
        executor.telemetry_sink,
        NoOpTelemetrySink,
    )


def test_custom_executor_configuration():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    policy = RetryPolicy(
        max_retries=4,
        base_delay_seconds=2.0,
        jitter_enabled=False,
    )

    executor = ReliableLLMProvider(
        provider,
        retry_policy=policy,
        max_concurrent_requests=10,
        telemetry_sink=sink,
    )

    assert executor.retry_policy is policy
    assert executor.max_concurrent_requests == 10
    assert executor.telemetry_sink is sink


@pytest.mark.parametrize(
    "invalid_provider",
    [None, object(), "mock", 123],
)
def test_invalid_provider_rejected(invalid_provider):
    with pytest.raises(
        TypeError,
        match="Provider must implement",
    ):
        ReliableLLMProvider(invalid_provider)


def test_nested_executor_rejected():
    executor = make_executor()

    with pytest.raises(
        ProviderConfigurationError,
        match="Nested reliability wrappers",
    ):
        ReliableLLMProvider(executor)


@pytest.mark.parametrize(
    "limit",
    [0, -1, 51, 100, True, False, 1.5, "3", None],
)
def test_invalid_concurrency_limit(limit):
    with pytest.raises(
        ProviderConfigurationError,
        match="Maximum concurrent requests",
    ):
        ReliableLLMProvider(
            StubProvider(),
            max_concurrent_requests=limit,
        )


@pytest.mark.parametrize("limit", [1, 2, 3, 25, 50])
def test_valid_concurrency_limit(limit):
    executor = ReliableLLMProvider(
        StubProvider(),
        max_concurrent_requests=limit,
    )

    assert executor.max_concurrent_requests == limit


@pytest.mark.parametrize(
    "provider_name",
    list(ProviderName),
)
def test_provider_identity_delegation(provider_name):
    provider = StubProvider(
        name=provider_name,
        model="test-model",
    )

    executor = make_executor(provider)

    assert executor.name == provider_name
    assert executor.model == "test-model"


def test_executor_from_settings():
    settings = LLMSettings(
        _env_file=None,
        provider=ProviderName.MOCK,
        model="pulse-mock-v1",
        max_retries=4,
        retry_base_delay_seconds=2.5,
        max_concurrent_requests=7,
    )

    sink = InMemoryTelemetrySink()

    executor = ReliableLLMProvider.from_settings(
        StubProvider(),
        settings,
        telemetry_sink=sink,
    )

    assert executor.retry_policy.max_retries == 4
    assert executor.retry_policy.base_delay_seconds == 2.5
    assert executor.max_concurrent_requests == 7
    assert executor.telemetry_sink is sink


def test_executor_settings_provider_mismatch():
    settings = LLMSettings(
        _env_file=None,
        provider=ProviderName.MOCK,
    )

    provider = StubProvider(
        name=ProviderName.GEMINI,
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="Provider does not match runtime settings",
    ):
        ReliableLLMProvider.from_settings(
            provider,
            settings,
        )


def test_executor_settings_model_mismatch():
    settings = LLMSettings(
        _env_file=None,
        provider=ProviderName.MOCK,
        model="expected-model",
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="Provider model does not match",
    ):
        ReliableLLMProvider.from_settings(
            StubProvider(model="different-model"),
            settings,
        )


def test_executor_respects_external_request_policy():
    settings = LLMSettings(
        _env_file=None,
        provider=ProviderName.GEMINI,
        model="test-model",
        allow_external_requests=False,
    )

    provider = StubProvider(
        name=ProviderName.GEMINI,
        model="test-model",
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="Non-mock provider requests are disabled",
    ):
        ReliableLLMProvider.from_settings(
            provider,
            settings,
        )


# ============================================================
# 3. Successful asynchronous execution
# ============================================================


def test_successful_execution():
    provider = StubProvider()
    executor = make_executor(provider)
    request = make_request()

    response = asyncio.run(executor.generate(request))

    assert response.request_id == request.request_id
    assert response.provider == provider.name
    assert response.model == provider.model
    assert response.content == '{"status":"success"}'
    assert response.finish_reason == FinishReason.STOP
    assert response.usage.total_tokens == 15

    assert len(provider.requests) == 1
    assert provider.handler.await_count == 1


def test_successful_execution_preserves_response():
    provider = StubProvider()
    request = make_request()
    expected = make_response(request)

    provider.handler.side_effect = None
    provider.handler.return_value = expected

    executor = make_executor(provider)

    response = asyncio.run(executor.generate(request))

    assert response is expected


def test_attempt_request_preserves_generation_parameters():
    provider = StubProvider()
    executor = make_executor(provider)
    request = make_request(timeout_seconds=10.0)

    asyncio.run(executor.generate(request))

    attempt = provider.requests[0]

    assert attempt.request_id == request.request_id
    assert attempt.system_prompt == request.system_prompt
    assert attempt.user_prompt == request.user_prompt

    assert attempt.generation.temperature == request.generation.temperature

    assert attempt.generation.max_output_tokens == request.generation.max_output_tokens

    assert attempt.generation.response_format == request.generation.response_format

    assert 0 < attempt.generation.timeout_seconds <= request.generation.timeout_seconds


def test_original_request_is_not_mutated():
    provider = StubProvider()
    executor = make_executor(provider)
    request = make_request()

    before = request.model_dump_json()

    asyncio.run(executor.generate(request))

    assert request.model_dump_json() == before


def test_successful_execution_with_no_telemetry_sink():
    executor = make_executor()

    response = asyncio.run(executor.generate(make_request()))

    assert response.finish_reason == FinishReason.STOP
    assert executor.telemetry_failures == 0


def test_successful_execution_telemetry():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    executor = make_executor(
        provider,
        telemetry_sink=sink,
    )

    request = make_request()

    response = asyncio.run(executor.generate(request))

    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.request_id == request.request_id
    assert event.provider == provider.name
    assert event.model == provider.model

    assert event.status == ExecutionStatus.SUCCESS
    assert event.error_category is None

    assert event.attempt_count == 1
    assert event.retry_count == 0

    assert event.finish_reason == response.finish_reason
    assert event.usage == response.usage

    assert event.duration_ms >= 0
    assert event.queue_duration_ms >= 0
    assert event.provider_duration_ms >= 0
    assert event.retry_delay_ms == 0

    assert event.timeout_budget_ms == 5000.0
    assert executor.telemetry_failures == 0


def test_successful_execution_without_token_usage():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    response = make_response(request).model_copy(update={"usage": None})

    provider.handler.side_effect = None
    provider.handler.return_value = response

    executor = make_executor(
        provider,
        telemetry_sink=sink,
    )

    result = asyncio.run(executor.generate(request))

    assert result.usage is None
    assert sink.events[0].usage is None
    assert sink.events[0].status == ExecutionStatus.SUCCESS


def test_sequential_execution():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    executor = make_executor(
        provider,
        telemetry_sink=sink,
    )

    async def scenario():
        responses = []

        for index in range(5):
            response = await executor.generate(make_request(f"request-{index}"))

            responses.append(response)

        return responses

    responses = asyncio.run(scenario())

    assert len(responses) == 5
    assert len(provider.requests) == 5
    assert len(sink.events) == 5

    assert [response.request_id for response in responses] == [
        f"request-{index}" for index in range(5)
    ]

    assert all(event.status == ExecutionStatus.SUCCESS for event in sink.events)


# ============================================================
# 4. Response identity and contract validation
# ============================================================


@pytest.mark.parametrize(
    "invalid_response",
    [None, {}, [], "invalid", 123],
)
def test_invalid_response_type_rejected(invalid_response):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    provider.handler.side_effect = None
    provider.handler.return_value = invalid_response

    executor = make_executor(
        provider,
        max_retries=2,
        telemetry_sink=sink,
    )

    with pytest.raises(
        ProviderResponseError,
        match="invalid response type",
    ):
        asyncio.run(executor.generate(make_request()))

    assert provider.handler.await_count == 1
    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.FAILED
    assert event.error_category == ExecutionErrorCategory.INVALID_RESPONSE

    assert event.attempt_count == 1
    assert event.retry_count == 0
    assert event.usage is None
    assert event.finish_reason is None


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "request_id",
            "different-request",
            "request identifier mismatch",
        ),
        (
            "provider",
            ProviderName.GEMINI,
            "Provider response identifier mismatch",
        ),
        (
            "model",
            "different-model",
            "response model mismatch",
        ),
    ],
)
def test_response_identity_mismatch(
    field,
    value,
    message,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    invalid_response = make_response(request).model_copy(update={field: value})

    provider.handler.side_effect = None
    provider.handler.return_value = invalid_response

    executor = make_executor(
        provider,
        max_retries=2,
        telemetry_sink=sink,
    )

    with pytest.raises(
        ProviderResponseError,
        match=message,
    ) as captured:
        asyncio.run(executor.generate(request))

    assert captured.value.provider == provider.name
    assert captured.value.request_id == request.request_id

    assert provider.handler.await_count == 1
    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.FAILED
    assert event.error_category == ExecutionErrorCategory.INVALID_RESPONSE

    assert event.attempt_count == 1
    assert event.retry_count == 0
    assert event.finish_reason is None
    assert event.usage is None


@pytest.mark.parametrize(
    "finish_reason",
    list(FinishReason),
)
def test_finish_reason_preservation(finish_reason):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    response = make_response(request).model_copy(update={"finish_reason": finish_reason})

    provider.handler.side_effect = None
    provider.handler.return_value = response

    executor = make_executor(
        provider,
        telemetry_sink=sink,
    )

    result = asyncio.run(executor.generate(request))

    assert result.finish_reason == finish_reason
    assert sink.events[0].finish_reason == finish_reason


# ============================================================
# 4. Retry orchestration and failure handling
# ============================================================


def make_provider_failure(error_type, request):
    return error_type(
        "Simulated provider failure",
        provider=ProviderName.MOCK,
        request_id=request.request_id,
    )


@pytest.mark.parametrize(
    "error_type",
    [
        ProviderTimeoutError,
        ProviderRateLimitError,
        ProviderUnavailableError,
    ],
)
@pytest.mark.parametrize("failure_count", [1, 2, 3])
def test_executor_recovers_from_transient_failures(
    error_type,
    failure_count,
):
    provider = StubProvider()
    request = make_request()
    response = make_response(request)

    provider.handler.side_effect = [
        make_provider_failure(error_type, request) for _ in range(failure_count)
    ] + [response]

    executor = make_executor(
        provider,
        max_retries=failure_count,
    )

    result = asyncio.run(executor.generate(request))

    assert result == response
    assert provider.handler.await_count == failure_count + 1
    assert len(provider.requests) == failure_count + 1


@pytest.mark.parametrize(
    "error_type",
    [
        ProviderAuthenticationError,
        ProviderConfigurationError,
        ProviderResponseError,
        ProviderError,
    ],
)
@pytest.mark.parametrize("max_retries", [0, 2, 5])
def test_executor_does_not_retry_permanent_failures(
    error_type,
    max_retries,
):
    provider = StubProvider()
    request = make_request()
    failure = make_provider_failure(error_type, request)

    provider.handler.side_effect = failure

    executor = make_executor(
        provider,
        max_retries=max_retries,
    )

    with pytest.raises(error_type) as captured:
        asyncio.run(executor.generate(request))

    assert captured.value is failure
    assert provider.handler.await_count == 1
    assert len(provider.requests) == 1


@pytest.mark.parametrize(
    "error_type",
    [
        ProviderTimeoutError,
        ProviderRateLimitError,
        ProviderUnavailableError,
    ],
)
@pytest.mark.parametrize("max_retries", [0, 1, 2, 5])
def test_executor_exhausts_retry_budget(
    error_type,
    max_retries,
):
    provider = StubProvider()
    request = make_request()

    failures = [make_provider_failure(error_type, request) for _ in range(max_retries + 1)]

    provider.handler.side_effect = failures

    executor = make_executor(
        provider,
        max_retries=max_retries,
    )

    with pytest.raises(error_type) as captured:
        asyncio.run(executor.generate(request))

    assert captured.value is failures[-1]
    assert provider.handler.await_count == max_retries + 1
    assert len(provider.requests) == max_retries + 1


@pytest.mark.parametrize(
    "terminal_error",
    [
        ProviderAuthenticationError,
        ProviderConfigurationError,
        ProviderResponseError,
    ],
)
def test_executor_stops_on_permanent_failure_after_retry(
    terminal_error,
):
    provider = StubProvider()
    request = make_request()

    permanent_failure = make_provider_failure(
        terminal_error,
        request,
    )

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        permanent_failure,
        make_response(request),
    ]

    executor = make_executor(
        provider,
        max_retries=5,
    )

    with pytest.raises(terminal_error) as captured:
        asyncio.run(executor.generate(request))

    assert captured.value is permanent_failure
    assert provider.handler.await_count == 2


def test_executor_recovers_from_mixed_transient_failures():
    provider = StubProvider()
    request = make_request()
    response = make_response(request)

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        make_provider_failure(
            ProviderRateLimitError,
            request,
        ),
        make_provider_failure(
            ProviderTimeoutError,
            request,
        ),
        response,
    ]

    executor = make_executor(
        provider,
        max_retries=3,
    )

    result = asyncio.run(executor.generate(request))

    assert result == response
    assert provider.handler.await_count == 4


@pytest.mark.parametrize(
    "error_type",
    [
        RuntimeError,
        ValueError,
        TypeError,
        OSError,
    ],
)
def test_executor_does_not_retry_internal_exceptions(
    error_type,
):
    provider = StubProvider()
    request = make_request()

    failure = error_type("Simulated internal failure")

    provider.handler.side_effect = failure

    executor = make_executor(
        provider,
        max_retries=5,
    )

    with pytest.raises(error_type) as captured:
        asyncio.run(executor.generate(request))

    assert captured.value is failure
    assert provider.handler.await_count == 1


def test_executor_preserves_request_identity_across_retries():
    provider = StubProvider()
    request = make_request()
    response = make_response(request)

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        make_provider_failure(
            ProviderRateLimitError,
            request,
        ),
        response,
    ]

    executor = make_executor(
        provider,
        max_retries=2,
    )

    original = request.model_dump()

    result = asyncio.run(executor.generate(request))

    assert result == response
    assert len(provider.requests) == 3
    assert request.model_dump() == original

    for attempt in provider.requests:
        assert attempt.request_id == request.request_id
        assert attempt.system_prompt == request.system_prompt
        assert attempt.user_prompt == request.user_prompt

        assert attempt.generation.temperature == request.generation.temperature
        assert attempt.generation.max_output_tokens == request.generation.max_output_tokens
        assert attempt.generation.response_format == request.generation.response_format

        assert 0 < attempt.generation.timeout_seconds <= request.generation.timeout_seconds


def test_executor_retry_attempt_deadlines_decrease():
    provider = StubProvider()
    request = make_request()

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        make_provider_failure(
            ProviderRateLimitError,
            request,
        ),
        make_response(request),
    ]

    executor = ReliableLLMProvider(
        provider,
        retry_policy=RetryPolicy(
            max_retries=2,
            base_delay_seconds=0.1,
            jitter_enabled=False,
        ),
    )

    result = asyncio.run(executor.generate(request))

    timeouts = [attempt.generation.timeout_seconds for attempt in provider.requests]

    assert result.request_id == request.request_id
    assert len(timeouts) == 3

    assert request.generation.timeout_seconds >= timeouts[0] > timeouts[1] > timeouts[2] > 0

    assert provider.handler.await_count == 3


def test_executor_reuses_capacity_after_terminal_failure():
    provider = StubProvider()

    first_request = make_request("failed-request")
    second_request = make_request("successful-request")

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderAuthenticationError,
            first_request,
        ),
        make_response(second_request),
    ]

    executor = make_executor(
        provider,
        max_retries=2,
        max_concurrent_requests=1,
    )

    async def scenario():
        with pytest.raises(ProviderAuthenticationError):
            await executor.generate(first_request)

        return await executor.generate(second_request)

    result = asyncio.run(scenario())

    assert result.request_id == second_request.request_id
    assert provider.handler.await_count == 2


def test_executor_retry_backoff_sequence(monkeypatch):
    provider = StubProvider()
    request = make_request()

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        make_response(request),
    ]

    delays = []

    async def record_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(
        "pulse.agents.executor.asyncio.sleep",
        record_sleep,
    )

    executor = ReliableLLMProvider(
        provider,
        retry_policy=RetryPolicy(
            max_retries=3,
            base_delay_seconds=0.1,
            max_delay_seconds=1.0,
            jitter_enabled=False,
        ),
    )

    result = asyncio.run(executor.generate(request))

    assert result.request_id == request.request_id
    assert delays == pytest.approx([0.1, 0.2, 0.4])
    assert provider.handler.await_count == 4


def test_executor_retry_backoff_respects_cap(monkeypatch):
    provider = StubProvider()
    request = make_request()

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        )
        for _ in range(4)
    ] + [make_response(request)]

    delays = []

    async def record_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(
        "pulse.agents.executor.asyncio.sleep",
        record_sleep,
    )

    executor = ReliableLLMProvider(
        provider,
        retry_policy=RetryPolicy(
            max_retries=4,
            base_delay_seconds=0.1,
            max_delay_seconds=0.25,
            jitter_enabled=False,
        ),
    )

    asyncio.run(executor.generate(request))

    assert delays == pytest.approx([0.1, 0.2, 0.25, 0.25])
    assert provider.handler.await_count == 5


def test_executor_uses_injected_retry_jitter(monkeypatch):
    provider = StubProvider()
    request = make_request()

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderRateLimitError,
            request,
        ),
        make_provider_failure(
            ProviderRateLimitError,
            request,
        ),
        make_response(request),
    ]

    delays = []
    jitter_bounds = []

    def deterministic_jitter(lower, upper):
        jitter_bounds.append((lower, upper))
        return upper / 2

    async def record_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(
        "pulse.agents.executor.asyncio.sleep",
        record_sleep,
    )

    executor = ReliableLLMProvider(
        provider,
        retry_policy=RetryPolicy(
            max_retries=2,
            base_delay_seconds=0.2,
            jitter_enabled=True,
        ),
        random_source=deterministic_jitter,
    )

    asyncio.run(executor.generate(request))

    assert jitter_bounds == [
        (0.0, 0.2),
        (0.0, 0.4),
    ]
    assert delays == pytest.approx([0.1, 0.2])
    assert provider.handler.await_count == 3


def test_executor_does_not_sleep_after_retry_exhaustion(
    monkeypatch,
):
    provider = StubProvider()
    request = make_request()

    provider.handler.side_effect = make_provider_failure(
        ProviderUnavailableError,
        request,
    )

    sleep = AsyncMock()

    monkeypatch.setattr(
        "pulse.agents.executor.asyncio.sleep",
        sleep,
    )

    executor = make_executor(
        provider,
        max_retries=2,
    )

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(executor.generate(request))

    assert provider.handler.await_count == 3
    assert sleep.await_count == 2


def test_executor_does_not_sleep_for_permanent_failure(
    monkeypatch,
):
    provider = StubProvider()
    request = make_request()

    provider.handler.side_effect = make_provider_failure(
        ProviderAuthenticationError,
        request,
    )

    sleep = AsyncMock()

    monkeypatch.setattr(
        "pulse.agents.executor.asyncio.sleep",
        sleep,
    )

    executor = make_executor(
        provider,
        max_retries=5,
    )

    with pytest.raises(ProviderAuthenticationError):
        asyncio.run(executor.generate(request))

    assert provider.handler.await_count == 1
    sleep.assert_not_awaited()


@pytest.mark.parametrize(
    ("error_type", "expected_category"),
    [
        (
            ProviderConfigurationError,
            ExecutionErrorCategory.CONFIGURATION,
        ),
        (
            ProviderAuthenticationError,
            ExecutionErrorCategory.AUTHENTICATION,
        ),
        (
            ProviderTimeoutError,
            ExecutionErrorCategory.TIMEOUT,
        ),
        (
            ProviderRateLimitError,
            ExecutionErrorCategory.RATE_LIMIT,
        ),
        (
            ProviderUnavailableError,
            ExecutionErrorCategory.UNAVAILABLE,
        ),
        (
            ProviderResponseError,
            ExecutionErrorCategory.INVALID_RESPONSE,
        ),
        (
            ProviderError,
            ExecutionErrorCategory.INTERNAL,
        ),
        (
            RuntimeError,
            ExecutionErrorCategory.INTERNAL,
        ),
        (
            ValueError,
            ExecutionErrorCategory.INTERNAL,
        ),
        (
            asyncio.CancelledError,
            ExecutionErrorCategory.CANCELLED,
        ),
    ],
)
def test_executor_failure_classification(
    error_type,
    expected_category,
):
    if issubclass(error_type, ProviderError):
        error = error_type(
            "Sensitive simulated error details",
            provider=ProviderName.MOCK,
            request_id="classification-test",
        )
    else:
        error = error_type("Sensitive simulated error details")

    assert ReliableLLMProvider._classify_error(error) == expected_category


# ============================================================
# 5. Retry telemetry reconciliation
# ============================================================


@pytest.mark.parametrize(
    "error_type",
    [
        ProviderTimeoutError,
        ProviderRateLimitError,
        ProviderUnavailableError,
    ],
)
@pytest.mark.parametrize("failure_count", [1, 2, 3])
def test_retry_telemetry_success_after_failures(
    error_type,
    failure_count,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()
    response = make_response(request)

    provider.handler.side_effect = [
        make_provider_failure(error_type, request) for _ in range(failure_count)
    ] + [response]

    executor = make_executor(
        provider,
        max_retries=failure_count,
        telemetry_sink=sink,
    )

    result = asyncio.run(executor.generate(request))

    assert result == response
    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.request_id == request.request_id
    assert event.provider == provider.name
    assert event.model == provider.model

    assert event.status == ExecutionStatus.SUCCESS
    assert event.error_category is None

    assert event.attempt_count == failure_count + 1
    assert event.retry_count == failure_count

    assert event.finish_reason == response.finish_reason
    assert event.usage == response.usage

    assert event.timeout_budget_ms == 5000.0
    assert executor.telemetry_failures == 0

    assert event.attempt_count == provider.handler.await_count


@pytest.mark.parametrize(
    ("error_type", "status", "category"),
    [
        (
            ProviderTimeoutError,
            ExecutionStatus.TIMEOUT,
            ExecutionErrorCategory.TIMEOUT,
        ),
        (
            ProviderRateLimitError,
            ExecutionStatus.FAILED,
            ExecutionErrorCategory.RATE_LIMIT,
        ),
        (
            ProviderUnavailableError,
            ExecutionStatus.FAILED,
            ExecutionErrorCategory.UNAVAILABLE,
        ),
    ],
)
@pytest.mark.parametrize("max_retries", [0, 1, 2, 3])
def test_retry_telemetry_exhausted_budget(
    error_type,
    status,
    category,
    max_retries,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    provider.handler.side_effect = [
        make_provider_failure(error_type, request) for _ in range(max_retries + 1)
    ]

    executor = make_executor(
        provider,
        max_retries=max_retries,
        telemetry_sink=sink,
    )

    with pytest.raises(error_type):
        asyncio.run(executor.generate(request))

    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.request_id == request.request_id
    assert event.status == status
    assert event.error_category == category

    assert event.attempt_count == max_retries + 1
    assert event.retry_count == max_retries

    assert event.usage is None
    assert event.finish_reason is None

    assert event.attempt_count == provider.handler.await_count
    assert executor.telemetry_failures == 0

    if max_retries == 0:
        assert event.retry_delay_ms == 0


@pytest.mark.parametrize(
    ("error_type", "category"),
    [
        (
            ProviderAuthenticationError,
            ExecutionErrorCategory.AUTHENTICATION,
        ),
        (
            ProviderConfigurationError,
            ExecutionErrorCategory.CONFIGURATION,
        ),
        (
            ProviderResponseError,
            ExecutionErrorCategory.INVALID_RESPONSE,
        ),
        (
            ProviderError,
            ExecutionErrorCategory.INTERNAL,
        ),
    ],
)
def test_retry_telemetry_permanent_failure(
    error_type,
    category,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    provider.handler.side_effect = make_provider_failure(
        error_type,
        request,
    )

    executor = make_executor(
        provider,
        max_retries=5,
        telemetry_sink=sink,
    )

    with pytest.raises(error_type):
        asyncio.run(executor.generate(request))

    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.FAILED
    assert event.error_category == category

    assert event.attempt_count == 1
    assert event.retry_count == 0
    assert event.retry_delay_ms == 0

    assert event.usage is None
    assert event.finish_reason is None

    assert executor.telemetry_failures == 0


@pytest.mark.parametrize(
    ("error_type", "category"),
    [
        (
            ProviderAuthenticationError,
            ExecutionErrorCategory.AUTHENTICATION,
        ),
        (
            ProviderConfigurationError,
            ExecutionErrorCategory.CONFIGURATION,
        ),
        (
            ProviderResponseError,
            ExecutionErrorCategory.INVALID_RESPONSE,
        ),
    ],
)
def test_retry_telemetry_terminal_failure_after_retry(
    error_type,
    category,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        make_provider_failure(
            error_type,
            request,
        ),
    ]

    executor = make_executor(
        provider,
        max_retries=5,
        telemetry_sink=sink,
    )

    with pytest.raises(error_type):
        asyncio.run(executor.generate(request))

    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.FAILED
    assert event.error_category == category

    assert event.attempt_count == 2
    assert event.retry_count == 1

    assert event.usage is None
    assert event.finish_reason is None

    assert provider.handler.await_count == 2
    assert executor.telemetry_failures == 0


@pytest.mark.parametrize("failure_count", [0, 1, 2, 3])
def test_retry_telemetry_duration_reconciliation(
    failure_count,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderUnavailableError,
            request,
        )
        for _ in range(failure_count)
    ] + [make_response(request)]

    executor = make_executor(
        provider,
        max_retries=failure_count,
        telemetry_sink=sink,
    )

    asyncio.run(executor.generate(request))

    assert len(sink.events) == 1

    event = sink.events[0]

    measured_duration = event.queue_duration_ms + event.provider_duration_ms + event.retry_delay_ms

    assert event.duration_ms >= 0
    assert event.queue_duration_ms >= 0
    assert event.provider_duration_ms >= 0
    assert event.retry_delay_ms >= 0

    assert measured_duration <= event.duration_ms + 1.0

    assert event.attempt_count == failure_count + 1
    assert event.retry_count == failure_count

    if failure_count == 0:
        assert event.retry_delay_ms == 0

    assert executor.telemetry_failures == 0


def test_retry_telemetry_does_not_fabricate_usage():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()
    request = make_request()

    response = make_response(request).model_copy(update={"usage": None})

    provider.handler.side_effect = [
        make_provider_failure(
            ProviderRateLimitError,
            request,
        ),
        make_provider_failure(
            ProviderUnavailableError,
            request,
        ),
        response,
    ]

    executor = make_executor(
        provider,
        max_retries=2,
        telemetry_sink=sink,
    )

    result = asyncio.run(executor.generate(request))

    assert result.usage is None
    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.SUCCESS
    assert event.attempt_count == 3
    assert event.retry_count == 2
    assert event.usage is None
    assert executor.telemetry_failures == 0


@pytest.mark.parametrize("successful", [True, False])
def test_retry_telemetry_excludes_sensitive_content(
    successful,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    request = LLMRequest(
        request_id="telemetry-security-test",
        system_prompt="PRIVATE_SYSTEM_PROMPT_123",
        user_prompt="PRIVATE_USER_PROMPT_456",
        generation=GenerationConfig(
            timeout_seconds=5.0,
        ),
    )

    transient_failure = ProviderUnavailableError(
        "PRIVATE_EXCEPTION_SECRET_789",
        provider=provider.name,
        request_id=request.request_id,
    )

    if successful:
        response = make_response(request).model_copy(
            update={
                "content": "PRIVATE_RESPONSE_CONTENT_ABC",
            }
        )

        provider.handler.side_effect = [
            transient_failure,
            response,
        ]
    else:
        provider.handler.side_effect = [
            transient_failure,
            ProviderAuthenticationError(
                "PRIVATE_API_KEY_XYZ",
                provider=provider.name,
                request_id=request.request_id,
            ),
        ]

    executor = make_executor(
        provider,
        max_retries=2,
        telemetry_sink=sink,
    )

    if successful:
        asyncio.run(executor.generate(request))
    else:
        with pytest.raises(ProviderAuthenticationError):
            asyncio.run(executor.generate(request))

    assert len(sink.events) == 1

    serialized = sink.events[0].model_dump_json()

    for secret in (
        "PRIVATE_SYSTEM_PROMPT_123",
        "PRIVATE_USER_PROMPT_456",
        "PRIVATE_EXCEPTION_SECRET_789",
        "PRIVATE_RESPONSE_CONTENT_ABC",
        "PRIVATE_API_KEY_XYZ",
    ):
        assert secret not in serialized

    assert executor.telemetry_failures == 0


# ============================================================
# 6. Deadline enforcement and timeout isolation
# ============================================================


@pytest.mark.parametrize(
    "remaining_seconds",
    [0.0, -0.001, -1.0, -100.0],
)
def test_deadline_expired_attempt_rejected(
    remaining_seconds,
):
    executor = make_executor()
    request = make_request()

    with pytest.raises(
        ProviderTimeoutError,
        match="LLM execution deadline exceeded",
    ) as captured:
        executor._build_attempt_request(
            request,
            remaining_seconds,
        )

    assert captured.value.provider == executor.name
    assert captured.value.request_id == request.request_id


@pytest.mark.parametrize(
    ("remaining_seconds", "expected_timeout"),
    [
        (0.001, 0.001),
        (0.1, 0.1),
        (1.0, 1.0),
        (2.5, 2.5),
        (5.0, 5.0),
        (10.0, 5.0),
        (100.0, 5.0),
    ],
)
def test_deadline_attempt_budget_is_bounded(
    remaining_seconds,
    expected_timeout,
):
    executor = make_executor()
    request = make_request(timeout_seconds=5.0)

    attempt = executor._build_attempt_request(
        request,
        remaining_seconds,
    )

    assert attempt.generation.timeout_seconds == pytest.approx(expected_timeout)

    assert attempt.request_id == request.request_id
    assert attempt.system_prompt == request.system_prompt
    assert attempt.user_prompt == request.user_prompt

    assert request.generation.timeout_seconds == 5.0


def test_deadline_unresponsive_provider():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    request = make_request(
        timeout_seconds=0.1,
    )

    async def unresponsive_provider(attempt):
        await asyncio.Event().wait()

    provider.handler.side_effect = unresponsive_provider

    executor = make_executor(
        provider,
        max_retries=5,
        telemetry_sink=sink,
    )

    with pytest.raises(
        ProviderTimeoutError,
        match="LLM execution deadline exceeded",
    ) as captured:
        asyncio.run(executor.generate(request))

    assert captured.value.provider == provider.name
    assert captured.value.request_id == request.request_id

    assert provider.handler.await_count == 1
    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.TIMEOUT
    assert event.error_category == ExecutionErrorCategory.TIMEOUT

    assert event.attempt_count == 1
    assert event.retry_count == 0

    assert event.finish_reason is None
    assert event.usage is None

    assert executor.telemetry_failures == 0


@pytest.mark.parametrize(
    "error_type",
    [
        ProviderTimeoutError,
        ProviderRateLimitError,
        ProviderUnavailableError,
    ],
)
def test_deadline_rejects_unaffordable_retry(
    error_type,
    monkeypatch,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    request = make_request(
        timeout_seconds=0.5,
    )

    provider.handler.side_effect = make_provider_failure(
        error_type,
        request,
    )

    sleep = AsyncMock()

    monkeypatch.setattr(
        "pulse.agents.executor.asyncio.sleep",
        sleep,
    )

    executor = ReliableLLMProvider(
        provider,
        retry_policy=RetryPolicy(
            max_retries=5,
            base_delay_seconds=1.0,
            max_delay_seconds=1.0,
            jitter_enabled=False,
        ),
        telemetry_sink=sink,
    )

    with pytest.raises(
        ProviderTimeoutError,
        match="LLM execution deadline exceeded",
    ):
        asyncio.run(executor.generate(request))

    assert provider.handler.await_count == 1

    sleep.assert_not_awaited()

    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.TIMEOUT
    assert event.error_category == ExecutionErrorCategory.TIMEOUT

    assert event.attempt_count == 1
    assert event.retry_count == 0
    assert event.retry_delay_ms == 0

    assert executor.telemetry_failures == 0


def test_deadline_expires_during_retry_backoff(
    monkeypatch,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    request = make_request(
        timeout_seconds=0.2,
    )

    provider.handler.side_effect = make_provider_failure(
        ProviderUnavailableError,
        request,
    )

    backoff_calls = []

    async def blocked_backoff(delay):
        backoff_calls.append(delay)
        await asyncio.Event().wait()

    monkeypatch.setattr(
        "pulse.agents.executor.asyncio.sleep",
        blocked_backoff,
    )

    executor = ReliableLLMProvider(
        provider,
        retry_policy=RetryPolicy(
            max_retries=3,
            base_delay_seconds=0.01,
            jitter_enabled=False,
        ),
        telemetry_sink=sink,
    )

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(executor.generate(request))

    assert len(backoff_calls) == 1
    assert provider.handler.await_count == 1

    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.TIMEOUT
    assert event.error_category == ExecutionErrorCategory.TIMEOUT

    assert event.attempt_count == 1
    assert event.retry_count == 0

    assert event.retry_delay_ms > 0
    assert event.finish_reason is None
    assert event.usage is None

    assert executor.telemetry_failures == 0


def test_deadline_expires_while_queued():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    executor = make_executor(
        provider,
        max_concurrent_requests=1,
        telemetry_sink=sink,
    )

    async def scenario():
        entered = asyncio.Event()
        release = asyncio.Event()

        first_request = make_request(
            "occupying-request",
            timeout_seconds=5.0,
        )

        queued_request = make_request(
            "queued-request",
            timeout_seconds=0.1,
        )

        async def controlled_provider(request):
            entered.set()
            await release.wait()
            return make_response(request)

        provider.handler.side_effect = controlled_provider

        first_task = asyncio.create_task(executor.generate(first_request))

        try:
            await asyncio.wait_for(
                entered.wait(),
                timeout=2.0,
            )

            with pytest.raises(ProviderTimeoutError):
                await executor.generate(queued_request)

            assert provider.handler.await_count == 1

        finally:
            release.set()
            await first_task

    asyncio.run(scenario())

    events = {event.request_id: event for event in sink.events}

    assert len(events) == 2

    queued = events["queued-request"]

    assert queued.status == ExecutionStatus.TIMEOUT
    assert queued.error_category == ExecutionErrorCategory.TIMEOUT

    assert queued.attempt_count == 0
    assert queued.retry_count == 0

    assert queued.queue_duration_ms > 0
    assert queued.provider_duration_ms == 0
    assert queued.retry_delay_ms == 0

    assert queued.finish_reason is None
    assert queued.usage is None

    assert events["occupying-request"].status == ExecutionStatus.SUCCESS

    assert executor.telemetry_failures == 0


def test_deadline_releases_capacity_after_timeout():
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    executor = make_executor(
        provider,
        max_concurrent_requests=1,
        telemetry_sink=sink,
    )

    async def controlled_provider(request):
        if request.request_id == "slow-request":
            await asyncio.Event().wait()

        return make_response(request)

    provider.handler.side_effect = controlled_provider

    async def scenario():
        slow_request = make_request(
            "slow-request",
            timeout_seconds=0.1,
        )

        healthy_request = make_request(
            "healthy-request",
            timeout_seconds=2.0,
        )

        with pytest.raises(ProviderTimeoutError):
            await executor.generate(slow_request)

        return await executor.generate(healthy_request)

    response = asyncio.run(scenario())

    assert response.request_id == "healthy-request"
    assert provider.handler.await_count == 2

    assert len(sink.events) == 2

    assert sink.events[0].status == ExecutionStatus.TIMEOUT
    assert sink.events[1].status == ExecutionStatus.SUCCESS

    assert executor.telemetry_failures == 0


def test_deadline_failure_before_first_attempt(
    monkeypatch,
):
    provider = StubProvider()
    sink = InMemoryTelemetrySink()

    request = make_request()

    executor = make_executor(
        provider,
        max_retries=5,
        telemetry_sink=sink,
    )

    def expired_attempt(request, remaining_seconds):
        raise executor._timeout_error(request)

    monkeypatch.setattr(
        executor,
        "_build_attempt_request",
        expired_attempt,
    )

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(executor.generate(request))

    provider.handler.assert_not_awaited()

    assert len(sink.events) == 1

    event = sink.events[0]

    assert event.status == ExecutionStatus.TIMEOUT
    assert event.error_category == ExecutionErrorCategory.TIMEOUT

    assert event.attempt_count == 0
    assert event.retry_count == 0

    assert event.provider_duration_ms == 0
    assert event.retry_delay_ms == 0

    assert executor.telemetry_failures == 0
