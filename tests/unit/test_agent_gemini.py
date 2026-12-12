"""Offline execution tests for the Gemini LLM provider."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr

from pulse.agents.config import LLMSettings
from pulse.agents.factory import create_provider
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
from pulse.agents.providers import GeminiLLMProvider

httpx = pytest.importorskip("httpx")
pytest.importorskip("google.genai")

from google.genai import errors, types


@pytest.fixture
def provider():
    """Create a Gemini provider without contacting the API."""

    return GeminiLLMProvider(
        model="test-gemini-model",
        api_key=SecretStr("fake-test-key"),
        allow_external_requests=True,
    )


@pytest.fixture
def request_data():
    """Create a standardized generation request."""

    return LLMRequest(
        request_id="PULSE-GEMINI-TEST-001",
        system_prompt="You are a revenue intelligence analyst.",
        user_prompt="Analyze validated incident evidence.",
        generation=GenerationConfig(
            temperature=0.0,
            max_output_tokens=1024,
            timeout_seconds=30,
            response_format="json",
        ),
    )


@pytest.fixture
def sdk_response():
    """Construct a successful Gemini SDK response."""

    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part(text='{"status":"TEST_FIXTURE"}')],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ],
        usage_metadata=(
            types.GenerateContentResponseUsageMetadata(
                prompt_token_count=100,
                candidates_token_count=40,
                thoughts_token_count=10,
                total_token_count=150,
            )
        ),
        response_id="gemini-test-response-001",
    )


@pytest.fixture
def mocked_client(
    monkeypatch,
    provider,
    sdk_response,
):
    """Replace the Gemini client with an offline test double."""

    generate_content = AsyncMock(
        return_value=sdk_response,
    )

    async_close = AsyncMock()
    sync_close = Mock()

    client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(
                generate_content=generate_content,
            ),
            aclose=async_close,
        ),
        close=sync_close,
    )

    constructor = Mock(return_value=client)

    monkeypatch.setattr(
        provider._genai,
        "Client",
        constructor,
    )

    return SimpleNamespace(
        constructor=constructor,
        generate=generate_content,
        async_close=async_close,
        sync_close=sync_close,
    )


def assert_cleanup(client):
    """Verify that both SDK clients were closed."""

    client.async_close.assert_awaited_once()
    client.sync_close.assert_called_once()


def test_successful_generation(
    provider,
    request_data,
    mocked_client,
):
    response = asyncio.run(provider.generate(request_data))

    assert response.provider == ProviderName.GEMINI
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

    assert response.provider_request_id == "gemini-test-response-001"

    mocked_client.generate.assert_awaited_once()
    assert_cleanup(mocked_client)


def test_sdk_request_parameters(
    provider,
    request_data,
    mocked_client,
):
    asyncio.run(provider.generate(request_data))

    constructor_args = mocked_client.constructor.call_args.kwargs

    assert constructor_args["vertexai"] is False
    assert constructor_args["api_key"] == "fake-test-key"

    http_options = constructor_args["http_options"]

    assert http_options.timeout == 30000
    assert http_options.retry_options.attempts == 1

    call_args = mocked_client.generate.call_args.kwargs

    assert call_args["model"] == provider.model
    assert call_args["contents"] == request_data.user_prompt

    config = call_args["config"]

    assert config.system_instruction == request_data.system_prompt
    assert config.temperature == 0.0
    assert config.max_output_tokens == 1024
    assert config.candidate_count == 1
    assert config.response_mime_type == "application/json"

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    ("code", "expected_exception", "retryable"),
    [
        (400, ProviderConfigurationError, False),
        (401, ProviderAuthenticationError, False),
        (403, ProviderAuthenticationError, False),
        (404, ProviderConfigurationError, False),
        (408, ProviderTimeoutError, True),
        (429, ProviderRateLimitError, True),
        (500, ProviderUnavailableError, True),
        (502, ProviderUnavailableError, True),
        (503, ProviderUnavailableError, True),
        (504, ProviderTimeoutError, True),
        (418, ProviderResponseError, False),
    ],
)
def test_api_error_normalization(
    provider,
    request_data,
    mocked_client,
    code,
    expected_exception,
    retryable,
):
    error_class = errors.ServerError if code >= 500 else errors.ClientError

    mocked_client.generate.side_effect = error_class(
        code,
        {
            "error": {
                "code": code,
                "message": "Simulated API error",
            }
        },
    )

    with pytest.raises(expected_exception) as captured:
        asyncio.run(provider.generate(request_data))

    error = captured.value

    assert error.retryable == retryable
    assert error.provider == ProviderName.GEMINI
    assert error.request_id == request_data.request_id

    assert "fake-test-key" not in str(error)

    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    "exception",
    [
        httpx.ConnectError("Simulated connection failure"),
        httpx.ReadError("Simulated network read failure"),
    ],
)
def test_network_failure(
    provider,
    request_data,
    mocked_client,
    exception,
):
    mocked_client.generate.side_effect = exception

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


def test_httpx_timeout(
    provider,
    request_data,
    mocked_client,
):
    mocked_client.generate.side_effect = httpx.ReadTimeout("Simulated SDK timeout")

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(provider.generate(request_data))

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


def test_no_response_candidates(
    provider,
    request_data,
    mocked_client,
):
    mocked_client.generate.return_value = types.GenerateContentResponse(
        candidates=[],
    )

    with pytest.raises(
        ProviderResponseError,
        match="no response candidates",
    ):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


def test_empty_response_content(
    provider,
    request_data,
    mocked_client,
):
    mocked_client.generate.return_value = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part(text=" ")],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )

    with pytest.raises(
        ProviderResponseError,
        match="empty response content",
    ):
        asyncio.run(provider.generate(request_data))

    assert_cleanup(mocked_client)


def test_missing_token_metadata(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.usage_metadata = None

    response = asyncio.run(provider.generate(request_data))

    assert response.usage is None
    assert_cleanup(mocked_client)


def test_invalid_token_metadata(
    provider,
    request_data,
    mocked_client,
    sdk_response,
):
    sdk_response.usage_metadata = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=100,
        total_token_count=50,
    )

    response = asyncio.run(provider.generate(request_data))

    assert response.usage is None
    assert_cleanup(mocked_client)


@pytest.mark.parametrize(
    ("sdk_reason", "expected"),
    [
        ("STOP", FinishReason.STOP),
        ("MAX_TOKENS", FinishReason.LENGTH),
        ("SAFETY", FinishReason.CONTENT_FILTER),
        ("RECITATION", FinishReason.CONTENT_FILTER),
        ("BLOCKLIST", FinishReason.CONTENT_FILTER),
        ("PROHIBITED_CONTENT", FinishReason.CONTENT_FILTER),
        ("SPII", FinishReason.CONTENT_FILTER),
        ("IMAGE_SAFETY", FinishReason.CONTENT_FILTER),
        ("IMAGE_PROHIBITED_CONTENT", FinishReason.CONTENT_FILTER),
        ("IMAGE_RECITATION", FinishReason.CONTENT_FILTER),
        ("OTHER", FinishReason.UNKNOWN),
        ("LANGUAGE", FinishReason.UNKNOWN),
        (None, FinishReason.UNKNOWN),
    ],
)
def test_finish_reason_normalization(
    provider,
    sdk_reason,
    expected,
):
    assert provider.normalize_finish_reason(sdk_reason) == expected


def test_factory_integration(
    request_data,
    mocked_client,
):
    settings = LLMSettings(
        _env_file=None,
        provider="gemini",
        model="test-gemini-model",
        gemini_api_key="fake-test-key",
        allow_external_requests=True,
    )

    selected_provider = create_provider(settings)

    assert isinstance(
        selected_provider,
        GeminiLLMProvider,
    )

    response = asyncio.run(selected_provider.generate(request_data))

    assert response.provider == ProviderName.GEMINI
    assert response.finish_reason == FinishReason.STOP

    assert_cleanup(mocked_client)


@pytest.mark.parametrize("valid", [True, False])
def test_incident_selection_and_usage(provider, mocked_client, sdk_response, valid):
    from pulse.agents.investigation import investigate
    from scripts.evaluate_ai import sample

    row = sample()[0]
    sdk_response.candidates[0].content.parts[0].text = json.dumps(
        {"incident_id": row.incident_id, "rank": 1, "action": 2 if valid else 999}
    )
    generation = GenerationConfig(max_output_tokens=123, temperature=0.25)
    result = asyncio.run(investigate(row, provider, generation=generation))
    assert mocked_client.generate.await_args.kwargs["config"].max_output_tokens == 123
    assert mocked_client.generate.await_args.kwargs["config"].temperature == 0.25
    assert result["mode"] == ("gemini" if valid else "rules")
    assert result["approval_required"] is True
    assert result["usage"] == {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}
    assert result["action"] == row.response.recommended_actions[1 if valid else 0]
    assert_cleanup(mocked_client)
