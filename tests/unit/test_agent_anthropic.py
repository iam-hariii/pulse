"""Offline execution tests for the Anthropic LLM provider."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr

from pulse.agents.config import LLMSettings
from pulse.agents.factory import (
    build_anthropic_provider,
    create_provider,
)
from pulse.agents.provider import (
    FinishReason,
    GenerationConfig,
    LLMProvider,
    LLMRequest,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderName,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from pulse.agents.providers import AnthropicLLMProvider

httpx = pytest.importorskip("httpx")
anthropic = pytest.importorskip("anthropic")


@pytest.fixture
def request_data():
    """Create a standardized generation request."""

    return LLMRequest(
        request_id="PULSE-ANTHROPIC-TEST-001",
        system_prompt="You are a revenue intelligence analyst.",
        user_prompt="Analyze incident evidence and return JSON.",
        generation=GenerationConfig(
            temperature=0.0,
            max_output_tokens=1024,
            timeout_seconds=30,
            response_format="json",
        ),
    )


@pytest.fixture
def sdk_response():
    """Create a simulated Anthropic response."""

    return SimpleNamespace(
        id="anthropic-test-response-001",
        stop_reason="end_turn",
        content=[
            SimpleNamespace(
                type="text",
                text='{"status":"TEST_FIXTURE","revenue_gap_usd":4000}',
            ),
        ],
        usage=SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
            cache_creation_input_tokens=20,
            cache_read_input_tokens=30,
        ),
    )


@pytest.fixture
def mocked_client(monkeypatch, sdk_response):
    """Replace the real SDK client with an offline client."""

    generate = AsyncMock(return_value=sdk_response)

    client = SimpleNamespace(
        messages=SimpleNamespace(
            create=generate,
        )
    )

    manager = AsyncMock()
    manager.__aenter__.return_value = client
    manager.__aexit__.return_value = False

    constructor = Mock(return_value=manager)

    monkeypatch.setattr(
        anthropic,
        "AsyncAnthropic",
        constructor,
    )

    return SimpleNamespace(
        constructor=constructor,
        manager=manager,
        generate=generate,
    )


@pytest.fixture
def provider(mocked_client):
    """Create an Anthropic provider with mocked SDK access."""

    return AnthropicLLMProvider(
        model="test-anthropic-model",
        api_key=SecretStr("fake-test-key"),
        allow_external_requests=True,
    )


def assert_cleanup(client):
    """Verify asynchronous resource cleanup."""

    client.manager.__aenter__.assert_awaited_once()
    client.manager.__aexit__.assert_awaited_once()


def test_provider_identity(provider):
    assert isinstance(provider, LLMProvider)
    assert provider.name == ProviderName.ANTHROPIC
    assert provider.model == "test-anthropic-model"


def test_string_credentials():
    provider = AnthropicLLMProvider(
        model=" test-anthropic-model ",
        api_key="fake-test-key",
        allow_external_requests=True,
    )

    assert provider.model == "test-anthropic-model"


@pytest.mark.parametrize(
    ("model", "api_key", "allowed", "message"),
    [
        (
            "test-model",
            "fake-test-key",
            False,
            "External Anthropic requests are disabled",
        ),
        (
            " ",
            "fake-test-key",
            True,
            "Anthropic model identifier cannot be empty",
        ),
        (
            "test-model",
            " ",
            True,
            "Anthropic API key is required",
        ),
    ],
)
def test_configuration_protection(
    model,
    api_key,
    allowed,
    message,
):
    with pytest.raises(
        ProviderConfigurationError,
        match=message,
    ) as captured:
        AnthropicLLMProvider(
            model=model,
            api_key=api_key,
            allow_external_requests=allowed,
        )

    assert captured.value.retryable is False
    assert captured.value.provider == ProviderName.ANTHROPIC


def test_missing_sdk(monkeypatch):
    def blocked_import(name):
        raise ImportError("Simulated missing SDK")

    monkeypatch.setattr(
        "pulse.agents.providers.anthropic.import_module",
        blocked_import,
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="Anthropic SDK is not installed",
    ):
        AnthropicLLMProvider._load_sdk()


def test_successful_generation(
    provider,
    request_data,
    mocked_client,
):
    response = asyncio.run(provider.generate(request_data))

    assert response.provider == ProviderName.ANTHROPIC
    assert response.model == provider.model
    assert response.request_id == request_data.request_id
    assert response.finish_reason == FinishReason.STOP
    assert response.latency_ms >= 0

    assert json.loads(response.content) == {
        "status": "TEST_FIXTURE",
        "revenue_gap_usd": 4000,
    }

    assert response.usage is not None
    assert response.usage.input_tokens == 150
    assert response.usage.output_tokens == 50
    assert response.usage.total_tokens == 200

    assert response.provider_request_id == ("anthropic-test-response-001")

    mocked_client.generate.assert_awaited_once()
    assert_cleanup(mocked_client)


def test_sdk_request_parameters(
    provider,
    request_data,
    mocked_client,
):
    asyncio.run(provider.generate(request_data))

    constructor_args = mocked_client.constructor.call_args.kwargs

    assert constructor_args["api_key"] == "fake-test-key"
    assert constructor_args["timeout"] == 30
    assert constructor_args["max_retries"] == 0
    assert constructor_args["base_url"] == "https://api.anthropic.com"

    call_args = mocked_client.generate.call_args.kwargs

    assert call_args["model"] == provider.model
    assert call_args["temperature"] == 0.0
    assert call_args["max_tokens"] == 1024

    assert call_args["system"].startswith(request_data.system_prompt)

    assert "Return only a valid JSON object" in call_args["system"]
    assert "Do not include Markdown code fences" in call_args["system"]

    assert call_args["messages"] == [
        {
            "role": "user",
            "content": request_data.user_prompt,
        },
    ]

    assert_cleanup(mocked_client)


def test_text_generation(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.content[0].text = "Simulated revenue analysis."

    text_request = request_data.model_copy(
        update={
            "generation": GenerationConfig(
                response_format="text",
            )
        }
    )

    response = asyncio.run(provider.generate(text_request))

    assert response.content == "Simulated revenue analysis."

    call_args = mocked_client.generate.call_args.kwargs

    assert call_args["system"] == request_data.system_prompt

    assert_cleanup(mocked_client)


def test_invalid_temperature(
    provider,
    request_data,
    mocked_client,
):
    invalid_request = request_data.model_copy(
        update={
            "generation": GenerationConfig(
                temperature=1.5,
            )
        }
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="Anthropic temperature must not exceed 1.0",
    ) as captured:
        asyncio.run(provider.generate(invalid_request))

    assert captured.value.retryable is False
    assert captured.value.request_id == request_data.request_id

    mocked_client.constructor.assert_not_called()


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("end_turn", FinishReason.STOP),
        ("stop_sequence", FinishReason.STOP),
        ("max_tokens", FinishReason.LENGTH),
        ("refusal", FinishReason.CONTENT_FILTER),
        ("tool_use", FinishReason.UNKNOWN),
        ("pause_turn", FinishReason.UNKNOWN),
        ("unexpected", FinishReason.UNKNOWN),
        (None, FinishReason.UNKNOWN),
    ],
)
def test_finish_reason_normalization(reason, expected):
    assert AnthropicLLMProvider._normalize_finish_reason(reason) == expected


def test_model_refusal(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.stop_reason = "refusal"
    sdk_response.content[0].text = "Simulated refusal."

    response = asyncio.run(provider.generate(request_data))

    assert response.finish_reason == FinishReason.CONTENT_FILTER
    assert response.content == "Simulated refusal."

    assert_cleanup(mocked_client)


def test_truncated_response(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.stop_reason = "max_tokens"
    sdk_response.content[0].text = '{"status":'

    response = asyncio.run(provider.generate(request_data))

    assert response.finish_reason == FinishReason.LENGTH
    assert response.content == '{"status":'

    assert_cleanup(mocked_client)


def test_multiple_text_blocks(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.content = [
        SimpleNamespace(type="text", text="First line"),
        SimpleNamespace(type="thinking", thinking="Ignored"),
        SimpleNamespace(type="text", text="Second line"),
        SimpleNamespace(type="text", text=123),
        SimpleNamespace(type="tool_use"),
        SimpleNamespace(),
    ]

    response = asyncio.run(provider.generate(request_data))

    assert response.content == "First line\nSecond line"

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    "blocks",
    [
        [],
        [SimpleNamespace(type="text", text="")],
        [SimpleNamespace(type="text", text="   ")],
        [SimpleNamespace(type="text", text=None)],
        [SimpleNamespace(type="text", text=123)],
        [SimpleNamespace(type="thinking")],
        [SimpleNamespace(type="tool_use")],
    ],
)
def test_empty_or_invalid_content(
    provider,
    request_data,
    mocked_client,
    sdk_response,
    blocks,
):
    sdk_response.content = blocks

    with pytest.raises(
        ProviderResponseError,
        match="no usable text content",
    ) as captured:
        asyncio.run(provider.generate(request_data))

    assert captured.value.retryable is False

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    "usage",
    [
        None,
        SimpleNamespace(),
        SimpleNamespace(input_tokens=100),
        SimpleNamespace(output_tokens=50),
        SimpleNamespace(
            input_tokens=None,
            output_tokens=50,
        ),
    ],
)
def test_missing_token_usage(
    provider,
    request_data,
    mocked_client,
    sdk_response,
    usage,
):
    sdk_response.usage = usage

    response = asyncio.run(provider.generate(request_data))

    assert response.usage is None

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    ("usage", "expected_input", "expected_total"),
    [
        (
            SimpleNamespace(
                input_tokens=100,
                output_tokens=50,
            ),
            100,
            150,
        ),
        (
            SimpleNamespace(
                input_tokens=100,
                output_tokens=50,
                cache_creation_input_tokens=None,
                cache_read_input_tokens=None,
            ),
            100,
            150,
        ),
        (
            SimpleNamespace(
                input_tokens=100,
                output_tokens=50,
                cache_creation_input_tokens=20,
                cache_read_input_tokens=30,
            ),
            150,
            200,
        ),
        (
            SimpleNamespace(
                input_tokens=100,
                output_tokens=50,
                cache_creation_input_tokens=0,
                cache_read_input_tokens=0,
            ),
            100,
            150,
        ),
    ],
)
def test_cached_token_normalization(
    usage,
    expected_input,
    expected_total,
):
    result = AnthropicLLMProvider._normalize_usage(usage)

    assert result is not None
    assert result.input_tokens == expected_input
    assert result.output_tokens == 50
    assert result.total_tokens == expected_total


def test_invalid_token_usage(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.usage = SimpleNamespace(
        input_tokens=-1,
        output_tokens=50,
    )

    with pytest.raises(ProviderResponseError):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


def test_missing_provider_request_id(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    del sdk_response.id

    response = asyncio.run(provider.generate(request_data))

    assert response.provider_request_id is None

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    ("error_name", "status", "expected", "retryable"),
    [
        (
            "AuthenticationError",
            401,
            ProviderAuthenticationError,
            False,
        ),
        (
            "PermissionDeniedError",
            403,
            ProviderAuthenticationError,
            False,
        ),
        (
            "RateLimitError",
            429,
            ProviderRateLimitError,
            True,
        ),
        (
            "InternalServerError",
            500,
            ProviderUnavailableError,
            True,
        ),
        (
            "APIStatusError",
            408,
            ProviderTimeoutError,
            True,
        ),
        (
            "APIStatusError",
            504,
            ProviderTimeoutError,
            True,
        ),
        (
            "APIStatusError",
            503,
            ProviderUnavailableError,
            True,
        ),
        (
            "BadRequestError",
            400,
            ProviderResponseError,
            False,
        ),
        (
            "APIStatusError",
            418,
            ProviderResponseError,
            False,
        ),
    ],
)
def test_api_error_normalization(
    provider,
    request_data,
    mocked_client,
    error_name,
    status,
    expected,
    retryable,
):
    request = httpx.Request(
        "POST",
        "https://api.anthropic.com/v1/messages",
    )

    response = httpx.Response(
        status,
        request=request,
    )

    error_class = getattr(anthropic, error_name)

    mocked_client.generate.side_effect = error_class(
        "Simulated error containing fake-test-key",
        response=response,
        body=None,
    )

    with pytest.raises(expected) as captured:
        asyncio.run(provider.generate(request_data))

    error = captured.value

    assert error.retryable == retryable
    assert error.provider == ProviderName.ANTHROPIC
    assert error.request_id == request_data.request_id
    assert "fake-test-key" not in str(error)

    mocked_client.generate.assert_awaited_once()

    assert_cleanup(mocked_client)


def test_connection_error(
    provider,
    request_data,
    mocked_client,
):
    request = httpx.Request(
        "POST",
        "https://api.anthropic.com/v1/messages",
    )

    mocked_client.generate.side_effect = anthropic.APIConnectionError(request=request)

    with pytest.raises(ProviderUnavailableError) as captured:
        asyncio.run(provider.generate(request_data))

    assert captured.value.retryable is True

    assert_cleanup(mocked_client)


def test_sdk_timeout(
    provider,
    request_data,
    mocked_client,
):
    request = httpx.Request(
        "POST",
        "https://api.anthropic.com/v1/messages",
    )

    mocked_client.generate.side_effect = anthropic.APITimeoutError(request=request)

    with pytest.raises(ProviderTimeoutError) as captured:
        asyncio.run(provider.generate(request_data))

    assert captured.value.retryable is True

    assert_cleanup(mocked_client)


def test_async_deadline(
    provider,
    request_data,
    mocked_client,
):
    async def slow_response(**kwargs):
        await asyncio.sleep(1)

    mocked_client.generate.side_effect = slow_response

    limited_request = request_data.model_copy(
        update={
            "generation": GenerationConfig(
                timeout_seconds=0.01,
            )
        }
    )

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(provider.generate(limited_request))

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    "error",
    [
        AttributeError("Simulated attribute failure"),
        ValueError("Simulated invalid response"),
        TypeError("Simulated invalid type"),
    ],
)
def test_unexpected_response_errors(
    provider,
    request_data,
    mocked_client,
    error,
):
    mocked_client.generate.side_effect = error

    with pytest.raises(
        ProviderResponseError,
        match="Anthropic returned an invalid response",
    ):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


def test_malformed_sdk_response(
    provider,
    request_data,
    mocked_client,
):
    mocked_client.generate.return_value = SimpleNamespace()

    with pytest.raises(ProviderResponseError):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


def test_provider_error_passthrough(
    provider,
    request_data,
    mocked_client,
):
    original = ProviderResponseError(
        "Existing normalized error",
        provider=ProviderName.ANTHROPIC,
        request_id=request_data.request_id,
    )

    mocked_client.generate.side_effect = original

    with pytest.raises(ProviderResponseError) as captured:
        asyncio.run(provider.generate(request_data))

    assert captured.value is original

    assert_cleanup(mocked_client)


def test_factory_integration(
    request_data,
    mocked_client,
):
    settings = LLMSettings(
        _env_file=None,
        provider="anthropic",
        model="test-anthropic-model",
        anthropic_api_key="fake-test-key",
        allow_external_requests=True,
    )

    selected_provider = create_provider(settings)

    assert isinstance(
        selected_provider,
        AnthropicLLMProvider,
    )

    response = asyncio.run(selected_provider.generate(request_data))

    assert response.provider == ProviderName.ANTHROPIC
    assert response.finish_reason == FinishReason.STOP

    assert_cleanup(mocked_client)


def test_factory_builder_missing_key():
    settings = LLMSettings(
        _env_file=None,
        provider="anthropic",
        model="test-anthropic-model",
        anthropic_api_key=None,
        allow_external_requests=True,
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="Anthropic API key is required",
    ):
        build_anthropic_provider(settings)


@pytest.mark.parametrize(
    "overrides",
    [
        {"allow_external_requests": False},
        {"model": None},
        {"anthropic_api_key": None},
    ],
)
def test_factory_security(overrides):
    arguments = {
        "provider": "anthropic",
        "model": "test-anthropic-model",
        "anthropic_api_key": "fake-test-key",
        "allow_external_requests": True,
    }

    arguments.update(overrides)

    settings = LLMSettings(
        _env_file=None,
        **arguments,
    )

    with pytest.raises(ProviderConfigurationError) as captured:
        create_provider(settings)

    assert captured.value.retryable is False
