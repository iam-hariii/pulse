"""Offline unit tests for the Pulse Ollama provider."""

import asyncio
import json

import httpx
import pytest

from pulse.agents.config import LLMSettings
from pulse.agents.factory import ProviderFactory, create_provider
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
from pulse.agents.providers import ollama as ollama_module
from pulse.agents.providers.ollama import OllamaLLMProvider

MODEL = "qwen2.5:1.5b"
BASE_URL = "http://localhost:11434"
REQUEST_ID = "PULSE-OLLAMA-TEST-001"


def make_request(
    response_format="json",
    timeout_seconds=10.0,
    temperature=0.0,
    max_output_tokens=512,
):
    return LLMRequest(
        request_id=REQUEST_ID,
        system_prompt="You are Pulse, an advisory-only assistant.",
        user_prompt="Investigate a simulated revenue anomaly.",
        generation=GenerationConfig(
            response_format=response_format,
            timeout_seconds=timeout_seconds,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        ),
    )


def valid_response(**overrides):
    response = {
        "model": MODEL,
        "message": {
            "role": "assistant",
            "content": '{"status":"SIMULATED"}',
        },
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 150,
        "eval_count": 80,
    }

    response.update(overrides)
    return response


def make_provider(handler, **overrides):
    def client_factory(**kwargs):
        return httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

    arguments = {
        "model": MODEL,
        "base_url": BASE_URL,
        "allow_external_requests": True,
        "client_factory": client_factory,
    }

    arguments.update(overrides)

    return OllamaLLMProvider(**arguments)


# ============================================================
# INITIALIZATION AND AUTHORIZATION
# ============================================================


def test_provider_initialization():
    provider = OllamaLLMProvider(
        model=MODEL,
        allow_external_requests=True,
    )

    assert isinstance(provider, LLMProvider)
    assert provider.name == ProviderName.OLLAMA
    assert provider.model == MODEL
    assert provider.base_url == BASE_URL


def test_model_whitespace_normalization():
    provider = OllamaLLMProvider(
        model=f"  {MODEL}  ",
        allow_external_requests=True,
    )

    assert provider.model == MODEL


def test_requests_disabled_by_default():
    with pytest.raises(ProviderConfigurationError) as exc:
        OllamaLLMProvider(model=MODEL)

    assert exc.value.provider == ProviderName.OLLAMA
    assert exc.value.retryable is False


@pytest.mark.parametrize("model", ["", " ", "\t"])
def test_empty_model_rejected(model):
    with pytest.raises(ProviderConfigurationError):
        OllamaLLMProvider(
            model=model,
            allow_external_requests=True,
        )


# ============================================================
# URL SECURITY
# ============================================================


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434",
        "http://127.0.0.1:11434",
        "http://[::1]:11434",
        "https://localhost:11434",
        "http://localhost",
        "http://localhost:1",
        "http://localhost:65535",
        "http://localhost:11434/",
        "  http://localhost:11434/  ",
    ],
)
def test_allowed_local_urls(url):
    provider = OllamaLLMProvider(
        model=MODEL,
        base_url=url,
        allow_external_requests=True,
    )

    assert provider.base_url == url.strip().rstrip("/")


@pytest.mark.parametrize(
    "url",
    [
        "",
        "localhost:11434",
        "ftp://localhost:11434",
        "file:///localhost",
        "https://example.com",
        "http://192.168.1.10:11434",
        "http://10.0.0.1:11434",
        "http://0.0.0.0:11434",
        "http://localhost.example.com",
        "http://localhost@evil.example",
        "http://user@localhost:11434",
        "http://user:secret@localhost:11434",
        "http://localhost:0",
        "http://localhost:65536",
        "http://localhost:invalid",
        "http://localhost:11434?token=secret",
        "http://localhost:11434#fragment",
        "http://localhost:11434/api/chat",
        "http://[::1",
        "http://",
    ],
)
def test_invalid_local_urls(url):
    with pytest.raises(ProviderConfigurationError) as exc:
        OllamaLLMProvider(
            model=MODEL,
            base_url=url,
            allow_external_requests=True,
        )

    assert exc.value.provider == ProviderName.OLLAMA
    assert exc.value.retryable is False


# ============================================================
# OPTIONAL DEPENDENCY
# ============================================================


def test_missing_httpx_dependency(monkeypatch):
    def missing_import(name):
        assert name == "httpx"
        raise ImportError("Simulated missing dependency")

    monkeypatch.setattr(
        ollama_module,
        "import_module",
        missing_import,
    )

    provider = OllamaLLMProvider(
        model=MODEL,
        allow_external_requests=True,
    )

    with pytest.raises(ProviderConfigurationError) as exc:
        asyncio.run(provider.generate(make_request()))

    assert "ollama extra" in str(exc.value)
    assert exc.value.provider == ProviderName.OLLAMA


# ============================================================
# SUCCESSFUL GENERATION
# ============================================================


def test_json_generation():
    captured = []

    def handler(request):
        captured.append(request)
        payload = json.loads(request.content)

        assert request.method == "POST"
        assert str(request.url) == f"{BASE_URL}/api/chat"
        assert payload["model"] == MODEL
        assert payload["stream"] is False
        assert payload["format"] == "json"
        assert payload["options"]["temperature"] == 0.0
        assert payload["options"]["num_predict"] == 512

        assert payload["messages"] == [
            {
                "role": "system",
                "content": make_request().system_prompt,
            },
            {
                "role": "user",
                "content": make_request().user_prompt,
            },
        ]

        return httpx.Response(
            200,
            json=valid_response(),
        )

    provider = make_provider(handler)
    response = asyncio.run(provider.generate(make_request()))

    assert response.request_id == REQUEST_ID
    assert response.provider == ProviderName.OLLAMA
    assert response.model == MODEL
    assert response.finish_reason == FinishReason.STOP
    assert response.latency_ms >= 0
    assert response.provider_request_id is None

    assert response.usage is not None
    assert response.usage.input_tokens == 150
    assert response.usage.output_tokens == 80
    assert response.usage.total_tokens == 230

    assert json.loads(response.content)["status"] == "SIMULATED"
    assert len(captured) == 1


def test_plain_text_generation():
    def handler(request):
        payload = json.loads(request.content)

        assert "format" not in payload

        return httpx.Response(
            200,
            json=valid_response(
                message={
                    "role": "assistant",
                    "content": "Simulated advisory response.",
                },
            ),
        )

    provider = make_provider(handler)

    response = asyncio.run(
        provider.generate(
            make_request(response_format="text"),
        )
    )

    assert response.content == "Simulated advisory response."


def test_custom_generation_options():
    def handler(request):
        payload = json.loads(request.content)

        assert payload["options"]["temperature"] == 0.7
        assert payload["options"]["num_predict"] == 1024

        return httpx.Response(200, json=valid_response())

    provider = make_provider(handler)

    response = asyncio.run(
        provider.generate(
            make_request(
                temperature=0.7,
                max_output_tokens=1024,
            )
        )
    )

    assert response.finish_reason == FinishReason.STOP


# ============================================================
# FINISH REASON NORMALIZATION
# ============================================================


@pytest.mark.parametrize(
    ("raw_reason", "expected"),
    [
        ("stop", FinishReason.STOP),
        ("length", FinishReason.LENGTH),
        ("content_filter", FinishReason.CONTENT_FILTER),
        ("unexpected", FinishReason.UNKNOWN),
        ("", FinishReason.UNKNOWN),
        (None, FinishReason.UNKNOWN),
    ],
)
def test_finish_reason_normalization(raw_reason, expected):
    def handler(request):
        return httpx.Response(
            200,
            json=valid_response(done_reason=raw_reason),
        )

    provider = make_provider(handler)
    response = asyncio.run(provider.generate(make_request()))

    assert response.finish_reason == expected


# ============================================================
# TOKEN ACCOUNTING
# ============================================================


@pytest.mark.parametrize(
    ("input_tokens", "output_tokens"),
    [
        (0, 0),
        (100, 0),
        (0, 100),
        (150, 80),
        (100000, 20000),
    ],
)
def test_valid_token_accounting(input_tokens, output_tokens):
    def handler(request):
        return httpx.Response(
            200,
            json=valid_response(
                prompt_eval_count=input_tokens,
                eval_count=output_tokens,
            ),
        )

    provider = make_provider(handler)
    response = asyncio.run(provider.generate(make_request()))

    assert response.usage is not None
    assert response.usage.input_tokens == input_tokens
    assert response.usage.output_tokens == output_tokens
    assert response.usage.total_tokens == input_tokens + output_tokens


@pytest.mark.parametrize(
    "missing_fields",
    [
        ("prompt_eval_count",),
        ("eval_count",),
        ("prompt_eval_count", "eval_count"),
    ],
)
def test_missing_token_usage(missing_fields):
    payload = valid_response()

    for field in missing_fields:
        payload.pop(field)

    def handler(request):
        return httpx.Response(200, json=payload)

    provider = make_provider(handler)
    response = asyncio.run(provider.generate(make_request()))

    assert response.usage is None


@pytest.mark.parametrize(
    ("input_tokens", "output_tokens"),
    [
        (-1, 80),
        (150, -1),
        ("150", 80),
        (150, "80"),
        (1.5, 80),
        (150, 2.5),
        (True, 80),
        (150, False),
        ([], 80),
        (150, {}),
    ],
)
def test_invalid_token_usage(input_tokens, output_tokens):
    def handler(request):
        return httpx.Response(
            200,
            json=valid_response(
                prompt_eval_count=input_tokens,
                eval_count=output_tokens,
            ),
        )

    provider = make_provider(handler)

    with pytest.raises(ProviderResponseError) as exc:
        asyncio.run(provider.generate(make_request()))

    assert exc.value.request_id == REQUEST_ID
    assert exc.value.retryable is False


# ============================================================
# INVALID RESPONSE OBJECTS
# ============================================================


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "invalid response",
        123,
        True,
        {},
        {"error": "SENSITIVE_SERVER_DETAILS"},
        valid_response(error="SENSITIVE_SERVER_DETAILS"),
        valid_response(done=False),
        valid_response(done=None),
        valid_response(done=1),
        valid_response(message=None),
        valid_response(message=[]),
        valid_response(message="invalid"),
        valid_response(message={}),
        valid_response(message={"content": ""}),
        valid_response(message={"content": "   "}),
        valid_response(message={"content": None}),
        valid_response(message={"content": 123}),
        valid_response(message={"content": []}),
        valid_response(done_reason=[]),
    ],
)
def test_invalid_response_objects(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    provider = make_provider(handler)

    with pytest.raises(ProviderResponseError) as exc:
        asyncio.run(provider.generate(make_request()))

    assert exc.value.provider == ProviderName.OLLAMA
    assert exc.value.request_id == REQUEST_ID
    assert exc.value.retryable is False
    assert "SENSITIVE_SERVER_DETAILS" not in str(exc.value)


def test_malformed_http_json():
    def handler(request):
        return httpx.Response(
            200,
            content=b'{"broken": invalid}',
        )

    provider = make_provider(handler)

    with pytest.raises(ProviderResponseError):
        asyncio.run(provider.generate(make_request()))


# ============================================================
# HTTP ERROR NORMALIZATION
# ============================================================


@pytest.mark.parametrize(
    ("status", "expected_error", "retryable"),
    [
        (400, ProviderResponseError, False),
        (401, ProviderAuthenticationError, False),
        (403, ProviderAuthenticationError, False),
        (404, ProviderConfigurationError, False),
        (408, ProviderTimeoutError, True),
        (409, ProviderResponseError, False),
        (422, ProviderResponseError, False),
        (429, ProviderRateLimitError, True),
        (500, ProviderUnavailableError, True),
        (502, ProviderUnavailableError, True),
        (503, ProviderUnavailableError, True),
        (504, ProviderTimeoutError, True),
    ],
)
def test_http_error_normalization(
    status,
    expected_error,
    retryable,
):
    def handler(request):
        return httpx.Response(
            status,
            json={"error": "SENSITIVE_SERVER_DETAILS"},
        )

    provider = make_provider(handler)

    with pytest.raises(expected_error) as exc:
        asyncio.run(provider.generate(make_request()))

    assert type(exc.value) is expected_error
    assert exc.value.retryable is retryable
    assert exc.value.request_id == REQUEST_ID
    assert exc.value.provider == ProviderName.OLLAMA
    assert "SENSITIVE_SERVER_DETAILS" not in str(exc.value)


# ============================================================
# TRANSPORT FAILURES AND TIMEOUTS
# ============================================================


@pytest.mark.parametrize(
    ("transport_error", "expected_error"),
    [
        (httpx.ConnectError, ProviderUnavailableError),
        (httpx.ReadError, ProviderUnavailableError),
        (httpx.WriteError, ProviderUnavailableError),
        (httpx.RemoteProtocolError, ProviderUnavailableError),
        (httpx.ConnectTimeout, ProviderTimeoutError),
        (httpx.ReadTimeout, ProviderTimeoutError),
        (httpx.WriteTimeout, ProviderTimeoutError),
        (httpx.PoolTimeout, ProviderTimeoutError),
    ],
)
def test_transport_failures(transport_error, expected_error):
    def handler(request):
        raise transport_error(
            "SENSITIVE_TRANSPORT_DETAILS",
            request=request,
        )

    provider = make_provider(handler)

    with pytest.raises(expected_error) as exc:
        asyncio.run(provider.generate(make_request()))

    assert exc.value.retryable is True
    assert exc.value.request_id == REQUEST_ID
    assert "SENSITIVE_TRANSPORT_DETAILS" not in str(exc.value)


def test_async_deadline():
    async def handler(request):
        await asyncio.sleep(1.0)
        return httpx.Response(200, json=valid_response())

    provider = make_provider(handler)

    with pytest.raises(ProviderTimeoutError) as exc:
        asyncio.run(
            provider.generate(
                make_request(timeout_seconds=0.05),
            )
        )

    assert exc.value.retryable is True
    assert exc.value.request_id == REQUEST_ID


# ============================================================
# HTTP CLIENT SECURITY AND RESOURCE MANAGEMENT
# ============================================================


def test_client_security_configuration():
    captured = []

    def handler(request):
        return httpx.Response(200, json=valid_response())

    def client_factory(**kwargs):
        captured.append(kwargs)

        return httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

    provider = OllamaLLMProvider(
        model=MODEL,
        allow_external_requests=True,
        client_factory=client_factory,
    )

    asyncio.run(
        provider.generate(
            make_request(timeout_seconds=7.0),
        )
    )

    assert len(captured) == 1
    assert captured[0]["base_url"] == BASE_URL
    assert captured[0]["timeout"] == 7.0
    assert captured[0]["follow_redirects"] is False
    assert captured[0]["trust_env"] is False


def test_redirect_not_followed():
    captured = []

    def handler(request):
        captured.append(request)

        return httpx.Response(
            302,
            headers={
                "Location": "https://example.com/api/chat",
            },
        )

    provider = make_provider(handler)

    with pytest.raises(ProviderResponseError):
        asyncio.run(provider.generate(make_request()))

    assert len(captured) == 1
    assert captured[0].url.host == "localhost"


@pytest.mark.parametrize("status", [200, 500])
def test_http_client_cleanup(status):
    clients = []

    def handler(request):
        return httpx.Response(
            status,
            json=valid_response(),
        )

    def client_factory(**kwargs):
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

        clients.append(client)
        return client

    provider = OllamaLLMProvider(
        model=MODEL,
        allow_external_requests=True,
        client_factory=client_factory,
    )

    if status == 200:
        asyncio.run(provider.generate(make_request()))
    else:
        with pytest.raises(ProviderUnavailableError):
            asyncio.run(provider.generate(make_request()))

    assert len(clients) == 1
    assert clients[0].is_closed


def test_default_client_factory(monkeypatch):
    original_client = httpx.AsyncClient
    captured = []

    def handler(request):
        return httpx.Response(200, json=valid_response())

    def fake_async_client(**kwargs):
        captured.append(kwargs)

        return original_client(
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        fake_async_client,
    )

    provider = OllamaLLMProvider(
        model=MODEL,
        allow_external_requests=True,
    )

    response = asyncio.run(provider.generate(make_request()))

    assert response.provider == ProviderName.OLLAMA
    assert len(captured) == 1


@pytest.mark.parametrize(
    "error_type",
    [AttributeError, ValueError, TypeError],
)
def test_invalid_client_behavior(error_type):
    def client_factory(**kwargs):
        raise error_type("SENSITIVE_CLIENT_DETAILS")

    provider = OllamaLLMProvider(
        model=MODEL,
        allow_external_requests=True,
        client_factory=client_factory,
    )

    with pytest.raises(ProviderResponseError) as exc:
        asyncio.run(provider.generate(make_request()))

    assert "SENSITIVE_CLIENT_DETAILS" not in str(exc.value)
    assert exc.value.request_id == REQUEST_ID


# ============================================================
# FACTORY INTEGRATION
# ============================================================


def test_ollama_registered():
    factory = ProviderFactory()

    assert factory.is_available(ProviderName.OLLAMA)
    assert ProviderName.OLLAMA in factory.available_providers


def test_complete_provider_registry():
    factory = ProviderFactory()

    assert set(factory.available_providers) == set(ProviderName)


def test_factory_creates_ollama():
    settings = LLMSettings(
        provider=ProviderName.OLLAMA,
        model=MODEL,
        allow_external_requests=True,
        ollama_base_url="http://127.0.0.1:11434",
    )

    provider = create_provider(settings)

    assert isinstance(provider, OllamaLLMProvider)
    assert provider.name == ProviderName.OLLAMA
    assert provider.model == MODEL
    assert provider.base_url == "http://127.0.0.1:11434"


def test_factory_requires_authorization():
    settings = LLMSettings(
        provider=ProviderName.OLLAMA,
        model=MODEL,
        allow_external_requests=False,
    )

    with pytest.raises(ProviderConfigurationError):
        create_provider(settings)


def test_factory_requires_model():
    settings = LLMSettings(
        provider=ProviderName.OLLAMA,
        model=None,
        allow_external_requests=True,
    )

    with pytest.raises(ProviderConfigurationError):
        create_provider(settings)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "ftp://localhost:11434",
        "http://192.168.1.10:11434",
    ],
)
def test_factory_rejects_invalid_endpoints(url):
    settings = LLMSettings(
        provider=ProviderName.OLLAMA,
        model=MODEL,
        allow_external_requests=True,
        ollama_base_url=url,
    )

    with pytest.raises(ProviderConfigurationError):
        create_provider(settings)
