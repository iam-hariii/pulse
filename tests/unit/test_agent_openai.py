"""Offline execution tests for the OpenAI LLM provider."""

import asyncio
import builtins
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr

from pulse.agents.config import LLMSettings
from pulse.agents.factory import (
    build_openai_provider,
    create_provider,
)
from pulse.agents.provider import (
    FinishReason,
    GenerationConfig,
    LLMRequest,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderName,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from pulse.agents.providers import OpenAILLMProvider

httpx = pytest.importorskip("httpx")
openai = pytest.importorskip("openai")


@pytest.fixture
def request_data():
    """Create a standardized generation request."""

    return LLMRequest(
        request_id="PULSE-OPENAI-TEST-001",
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
    """Create a simulated OpenAI response."""

    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(
                    content='{"status":"TEST_FIXTURE"}',
                    refusal=None,
                ),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
        ),
        _request_id="openai-test-response-001",
    )


@pytest.fixture
def mocked_client(sdk_response):
    """Create an asynchronous offline SDK client."""

    generate = AsyncMock(return_value=sdk_response)

    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=generate,
            )
        )
    )

    manager = AsyncMock()
    manager.__aenter__.return_value = client
    manager.__aexit__.return_value = False

    constructor = Mock(return_value=manager)

    return SimpleNamespace(
        constructor=constructor,
        manager=manager,
        generate=generate,
    )


@pytest.fixture
def provider(mocked_client):
    """Create a provider with an injected offline client."""

    return OpenAILLMProvider(
        model="test-openai-model",
        api_key=SecretStr("fake-test-key"),
        allow_external_requests=True,
        client_factory=mocked_client.constructor,
    )


def assert_cleanup(client):
    """Verify asynchronous client cleanup."""

    client.manager.__aenter__.assert_awaited_once()
    client.manager.__aexit__.assert_awaited_once()


def test_provider_identity(provider):
    assert provider.name == ProviderName.OPENAI
    assert provider.model == "test-openai-model"


def test_string_credentials():
    provider = OpenAILLMProvider(
        model=" test-openai-model ",
        api_key="fake-test-key",
        allow_external_requests=True,
    )

    assert provider.model == "test-openai-model"


@pytest.mark.parametrize(
    ("model", "api_key", "allowed", "message"),
    [
        (
            "test-model",
            "fake-test-key",
            False,
            "External OpenAI requests are disabled",
        ),
        (
            " ",
            "fake-test-key",
            True,
            "OpenAI model identifier cannot be empty",
        ),
        (
            "test-model",
            " ",
            True,
            "OpenAI API key is required",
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
        OpenAILLMProvider(
            model=model,
            api_key=api_key,
            allow_external_requests=allowed,
        )

    assert captured.value.retryable is False
    assert captured.value.provider == ProviderName.OPENAI


def test_missing_sdk(monkeypatch):
    original_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        if name == "openai":
            raise ImportError("Simulated missing SDK")

        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(
        builtins,
        "__import__",
        blocked_import,
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="OpenAI SDK is not installed",
    ):
        OpenAILLMProvider._load_sdk()


def test_successful_generation(
    provider,
    request_data,
    mocked_client,
):
    response = asyncio.run(provider.generate(request_data))

    assert response.provider == ProviderName.OPENAI
    assert response.model == provider.model
    assert response.request_id == request_data.request_id
    assert response.finish_reason == FinishReason.STOP
    assert response.latency_ms >= 0

    assert json.loads(response.content) == {
        "status": "TEST_FIXTURE",
    }

    assert response.usage is not None
    assert response.usage.input_tokens == 100
    assert response.usage.output_tokens == 50
    assert response.usage.total_tokens == 150

    assert response.provider_request_id == "openai-test-response-001"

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
    assert constructor_args["base_url"] == "https://api.openai.com/v1"

    call_args = mocked_client.generate.call_args.kwargs

    assert call_args["model"] == provider.model
    assert call_args["temperature"] == 0.0
    assert call_args["max_completion_tokens"] == 1024
    assert call_args["stream"] is False
    assert call_args["store"] is False

    assert call_args["response_format"] == {
        "type": "json_object",
    }

    assert call_args["messages"] == [
        {
            "role": "system",
            "content": request_data.system_prompt,
        },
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
    sdk_response.choices[0].message.content = "Simulated revenue analysis."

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

    assert "response_format" not in call_args

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("stop", FinishReason.STOP),
        ("length", FinishReason.LENGTH),
        ("content_filter", FinishReason.CONTENT_FILTER),
        ("tool_calls", FinishReason.UNKNOWN),
        ("function_call", FinishReason.UNKNOWN),
        ("unexpected", FinishReason.UNKNOWN),
        (None, FinishReason.UNKNOWN),
    ],
)
def test_finish_reason_normalization(reason, expected):
    assert OpenAILLMProvider._normalize_finish_reason(reason) == expected


def test_content_filter(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.choices[0].finish_reason = "content_filter"

    sdk_response.choices[0].message.content = None

    response = asyncio.run(provider.generate(request_data))

    assert response.finish_reason == FinishReason.CONTENT_FILTER

    assert response.content == "OpenAI response was blocked or refused."

    assert_cleanup(mocked_client)


def test_model_refusal(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.choices[0].message.refusal = "Simulated refusal"

    sdk_response.choices[0].message.content = None

    response = asyncio.run(provider.generate(request_data))

    assert response.finish_reason == FinishReason.CONTENT_FILTER

    assert response.content == "OpenAI response was blocked or refused."

    assert_cleanup(mocked_client)


def test_truncated_response(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.choices[0].finish_reason = "length"

    sdk_response.choices[0].message.content = '{"status":'

    response = asyncio.run(provider.generate(request_data))

    assert response.finish_reason == FinishReason.LENGTH
    assert response.content == '{"status":'

    assert_cleanup(mocked_client)


def test_no_response_choices(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.choices = []

    with pytest.raises(
        ProviderResponseError,
        match="no choices",
    ):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "   ",
        123,
    ],
)
def test_empty_or_invalid_content(
    provider,
    request_data,
    mocked_client,
    sdk_response,
    content,
):
    sdk_response.choices[0].message.content = content

    with pytest.raises(
        ProviderResponseError,
        match="no text",
    ):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    "usage",
    [
        None,
        SimpleNamespace(),
        SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=200,
        ),
        SimpleNamespace(
            prompt_tokens=-1,
            completion_tokens=50,
            total_tokens=49,
        ),
        SimpleNamespace(
            prompt_tokens=None,
            completion_tokens=50,
            total_tokens=50,
        ),
    ],
)
def test_invalid_or_missing_token_usage(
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


def test_missing_provider_request_id(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    del sdk_response._request_id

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
            "APIStatusError",
            409,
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
        "https://api.openai.com/v1/chat/completions",
    )

    response = httpx.Response(
        status,
        request=request,
    )

    error_class = getattr(openai, error_name)

    mocked_client.generate.side_effect = error_class(
        "Simulated error containing fake-test-key",
        response=response,
        body=None,
    )

    with pytest.raises(expected) as captured:
        asyncio.run(provider.generate(request_data))

    error = captured.value

    assert error.retryable == retryable
    assert error.provider == ProviderName.OPENAI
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
        "https://api.openai.com/v1/chat/completions",
    )

    mocked_client.generate.side_effect = openai.APIConnectionError(request=request)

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
        "https://api.openai.com/v1/chat/completions",
    )

    mocked_client.generate.side_effect = openai.APITimeoutError(request=request)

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
        match="unexpected response",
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
        provider=ProviderName.OPENAI,
        request_id=request_data.request_id,
    )

    mocked_client.generate.side_effect = original

    with pytest.raises(ProviderResponseError) as captured:
        asyncio.run(provider.generate(request_data))

    assert captured.value is original

    assert_cleanup(mocked_client)


def test_factory_integration(
    monkeypatch,
    request_data,
    mocked_client,
):
    monkeypatch.setattr(
        openai,
        "AsyncOpenAI",
        mocked_client.constructor,
    )

    settings = LLMSettings(
        _env_file=None,
        provider="openai",
        model="test-openai-model",
        openai_api_key="fake-test-key",
        allow_external_requests=True,
    )

    selected_provider = create_provider(settings)

    assert isinstance(
        selected_provider,
        OpenAILLMProvider,
    )

    response = asyncio.run(selected_provider.generate(request_data))

    assert response.provider == ProviderName.OPENAI
    assert response.finish_reason == FinishReason.STOP

    assert_cleanup(mocked_client)


def test_factory_builder_missing_key():
    settings = LLMSettings(
        _env_file=None,
        provider="openai",
        model="test-openai-model",
        openai_api_key=None,
        allow_external_requests=True,
    )

    with pytest.raises(
        ProviderConfigurationError,
        match="OpenAI API key is required",
    ):
        build_openai_provider(settings)


@pytest.mark.parametrize(
    "overrides",
    [
        {"allow_external_requests": False},
        {"model": None},
        {"openai_api_key": None},
    ],
)
def test_factory_security(overrides):
    arguments = {
        "provider": "openai",
        "model": "test-openai-model",
        "openai_api_key": "fake-test-key",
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
