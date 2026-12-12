"""Ollama local LLM provider implementation for Pulse."""

import asyncio
import time
from collections.abc import Callable
from importlib import import_module
from typing import Any
from urllib.parse import urlsplit

from pulse.agents.provider import (
    FinishReason,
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


class OllamaLLMProvider(LLMProvider):
    """Asynchronous Ollama REST API adapter."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
        *,
        allow_external_requests: bool = False,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:

        if not allow_external_requests:
            raise ProviderConfigurationError(
                "Ollama requests are disabled",
                provider=ProviderName.OLLAMA,
            )

        if not model.strip():
            raise ProviderConfigurationError(
                "Ollama model identifier cannot be empty",
                provider=ProviderName.OLLAMA,
            )

        self._model = model.strip()
        self._base_url = self._validate_base_url(base_url)
        self._client_factory = client_factory

    @property
    def name(self) -> ProviderName:
        return ProviderName.OLLAMA

    @property
    def model(self) -> str:
        return self._model

    @property
    def base_url(self) -> str:
        return self._base_url

    @staticmethod
    def _validate_base_url(base_url: str) -> str:
        """Validate the local Ollama server address."""

        normalized = base_url.strip().rstrip("/")

        try:
            parsed = urlsplit(normalized)
            port = parsed.port

            valid = (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                in (
                    "localhost",
                    "127.0.0.1",
                    "::1",
                )
                and parsed.username is None
                and parsed.password is None
                and not parsed.query
                and not parsed.fragment
                and not parsed.path
                and (port is None or 1 <= port <= 65535)
            )

        except ValueError:
            valid = False

        if not valid:
            raise ProviderConfigurationError(
                "Invalid local Ollama base URL",
                provider=ProviderName.OLLAMA,
            )

        return normalized

    @staticmethod
    def _load_sdk() -> Any:
        """Load the optional HTTPX dependency."""

        try:
            return import_module("httpx")

        except ImportError:
            raise ProviderConfigurationError(
                "HTTPX is not installed. Install Pulse with the ollama extra.",
                provider=ProviderName.OLLAMA,
            ) from None

    @staticmethod
    def _normalize_finish_reason(
        reason: str | None,
    ) -> FinishReason:

        mapping = {
            "stop": FinishReason.STOP,
            "length": FinishReason.LENGTH,
            "content_filter": FinishReason.CONTENT_FILTER,
        }

        return mapping.get(
            reason,
            FinishReason.UNKNOWN,
        )

    @staticmethod
    def _normalize_usage(
        response: dict[str, Any],
    ) -> TokenUsage | None:
        """Normalize Ollama token consumption."""

        input_tokens = response.get("prompt_eval_count")
        output_tokens = response.get("eval_count")

        if input_tokens is None or output_tokens is None:
            return None

        if (
            type(input_tokens) is not int
            or type(output_tokens) is not int
            or input_tokens < 0
            or output_tokens < 0
        ):
            raise ValueError("Invalid Ollama token counts")

        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
        )

    def _build_payload(
        self,
        request: LLMRequest,
    ) -> dict[str, Any]:
        """Build the Ollama chat API request."""

        generation = request.generation

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": request.system_prompt,
                },
                {
                    "role": "user",
                    "content": request.user_prompt,
                },
            ],
            "stream": False,
            "options": {
                "temperature": generation.temperature,
                "num_predict": generation.max_output_tokens,
            },
        }

        if generation.response_format == "json":
            payload["format"] = "json"

        return payload

    def _normalize_response(
        self,
        response: Any,
        request: LLMRequest,
        latency_ms: float,
    ) -> LLMResponse:
        """Convert an Ollama response into the Pulse contract."""

        metadata = {
            "provider": self.name,
            "request_id": request.request_id,
        }

        if not isinstance(response, dict):
            raise ProviderResponseError(
                "Ollama returned an invalid response object",
                **metadata,
            )

        if response.get("error"):
            raise ProviderResponseError(
                "Ollama reported a generation error",
                **metadata,
            )

        if response.get("done") is not True:
            raise ProviderResponseError(
                "Ollama generation did not complete",
                **metadata,
            )

        message = response.get("message")

        if not isinstance(message, dict):
            raise ProviderResponseError(
                "Ollama response contains no message",
                **metadata,
            )

        content = message.get("content")

        if not isinstance(content, str) or not content.strip():
            raise ProviderResponseError(
                "Ollama returned no usable text content",
                **metadata,
            )

        finish_reason = self._normalize_finish_reason(response.get("done_reason"))

        return LLMResponse(
            request_id=request.request_id,
            provider=self.name,
            model=self.model,
            content=content,
            finish_reason=finish_reason,
            latency_ms=latency_ms,
            usage=self._normalize_usage(response),
            provider_request_id=None,
        )

    def _normalize_error(
        self,
        error: Exception,
        request: LLMRequest,
        sdk: Any,
    ) -> ProviderError:
        """Translate HTTPX failures into Pulse provider errors."""

        metadata = {
            "provider": self.name,
            "request_id": request.request_id,
        }

        if isinstance(
            error,
            (TimeoutError, sdk.TimeoutException),
        ):
            return ProviderTimeoutError(
                "Ollama request timed out",
                **metadata,
            )

        if isinstance(error, sdk.HTTPStatusError):
            status = error.response.status_code

            if status in (401, 403):
                return ProviderAuthenticationError(
                    "Ollama authentication or permission failed",
                    **metadata,
                )

            if status in (408, 504):
                return ProviderTimeoutError(
                    "Ollama request timed out",
                    **metadata,
                )

            if status == 429:
                return ProviderRateLimitError(
                    "Ollama request limit exceeded",
                    **metadata,
                )

            if status == 404:
                return ProviderConfigurationError(
                    "Ollama model or endpoint was not found",
                    **metadata,
                )

            if status >= 500:
                return ProviderUnavailableError(
                    "Ollama service is unavailable",
                    **metadata,
                )

            return ProviderResponseError(
                "Ollama rejected the request",
                **metadata,
            )

        if isinstance(error, sdk.RequestError):
            return ProviderUnavailableError(
                "Ollama server could not be reached",
                **metadata,
            )

        return ProviderResponseError(
            "Ollama returned an invalid response",
            **metadata,
        )

    async def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Generate a normalized asynchronous response."""

        sdk = self._load_sdk()

        factory = self._client_factory if self._client_factory is not None else sdk.AsyncClient

        generation = request.generation
        payload = self._build_payload(request)

        start = time.perf_counter()

        try:
            async with asyncio.timeout(generation.timeout_seconds):
                async with factory(
                    base_url=self.base_url,
                    timeout=generation.timeout_seconds,
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    response = await client.post(
                        "/api/chat",
                        json=payload,
                    )

                    response.raise_for_status()

                    response_data = response.json()

            latency_ms = (time.perf_counter() - start) * 1000

            return self._normalize_response(
                response_data,
                request,
                latency_ms,
            )

        except ProviderError:
            raise

        except (
            TimeoutError,
            sdk.HTTPError,
            AttributeError,
            ValueError,
            TypeError,
        ) as error:
            raise self._normalize_error(
                error,
                request,
                sdk,
            ) from None
