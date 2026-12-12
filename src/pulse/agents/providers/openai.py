"""OpenAI LLM provider implementation for Pulse."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

from pydantic import SecretStr, ValidationError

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


class OpenAILLMProvider(LLMProvider):
    """Asynchronous OpenAI adapter with normalized responses."""

    def __init__(
        self,
        model: str,
        api_key: SecretStr | str,
        *,
        allow_external_requests: bool = False,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:

        if not allow_external_requests:
            raise ProviderConfigurationError(
                "External OpenAI requests are disabled",
                provider=ProviderName.OPENAI,
            )

        if not model.strip():
            raise ProviderConfigurationError(
                "OpenAI model identifier cannot be empty",
                provider=ProviderName.OPENAI,
            )

        secret = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)

        if not secret.get_secret_value().strip():
            raise ProviderConfigurationError(
                "OpenAI API key is required",
                provider=ProviderName.OPENAI,
            )

        self._model = model.strip()
        self._api_key = secret
        self._client_factory = client_factory

    @property
    def name(self) -> ProviderName:
        return ProviderName.OPENAI

    @property
    def model(self) -> str:
        return self._model

    @staticmethod
    def _load_sdk() -> Any:
        """Load the optional SDK only when required."""

        try:
            import openai

        except ImportError:
            raise ProviderConfigurationError(
                'OpenAI SDK is not installed. Install Pulse with the "openai" extra.',
                provider=ProviderName.OPENAI,
            ) from None

        return openai

    @staticmethod
    def _normalize_finish_reason(
        reason: str | None,
    ) -> FinishReason:

        mapping = {
            "stop": FinishReason.STOP,
            "length": FinishReason.LENGTH,
            "content_filter": FinishReason.CONTENT_FILTER,
        }

        return mapping.get(reason, FinishReason.UNKNOWN)

    @staticmethod
    def _normalize_usage(
        usage: Any,
    ) -> TokenUsage | None:

        if usage is None:
            return None

        try:
            return TokenUsage(
                input_tokens=usage.prompt_tokens,
                output_tokens=usage.completion_tokens,
                total_tokens=usage.total_tokens,
            )

        except (AttributeError, ValidationError, TypeError):
            return None

    def _normalize_error(
        self,
        error: Exception,
        sdk: Any,
        request_id: str,
    ) -> ProviderError:

        error_type: type[ProviderError]
        message: str

        if isinstance(
            error,
            (TimeoutError, sdk.APITimeoutError),
        ):
            error_type = ProviderTimeoutError
            message = "OpenAI request timed out"

        elif isinstance(
            error,
            (
                sdk.AuthenticationError,
                sdk.PermissionDeniedError,
            ),
        ):
            error_type = ProviderAuthenticationError
            message = "OpenAI authentication or permission failed"

        elif isinstance(error, sdk.RateLimitError):
            error_type = ProviderRateLimitError
            message = "OpenAI rate limit or quota exceeded"

        elif isinstance(
            error,
            (
                sdk.APIConnectionError,
                sdk.InternalServerError,
            ),
        ):
            error_type = ProviderUnavailableError
            message = "OpenAI service is unavailable"

        elif isinstance(error, sdk.APIStatusError):
            status = error.status_code

            if status in (408, 504):
                error_type = ProviderTimeoutError
                message = "OpenAI request timed out"

            elif status >= 500 or status == 409:
                error_type = ProviderUnavailableError
                message = "OpenAI service is unavailable"

            else:
                error_type = ProviderResponseError
                message = "OpenAI rejected the request"

        else:
            error_type = ProviderResponseError
            message = "OpenAI returned an unexpected response"

        return error_type(
            message,
            provider=self.name,
            request_id=request_id,
        )

    def _normalize_response(
        self,
        response: Any,
        request: LLMRequest,
        latency_ms: float,
    ) -> LLMResponse:

        if not response.choices:
            raise ProviderResponseError(
                "OpenAI response contains no choices",
                provider=self.name,
                request_id=request.request_id,
            )

        choice = response.choices[0]

        finish_reason = self._normalize_finish_reason(choice.finish_reason)

        if getattr(choice.message, "refusal", None):
            finish_reason = FinishReason.CONTENT_FILTER

        content = choice.message.content

        if finish_reason == FinishReason.CONTENT_FILTER:
            content = "OpenAI response was blocked or refused."

        if not isinstance(content, str) or not content.strip():
            raise ProviderResponseError(
                "OpenAI response contains no text",
                provider=self.name,
                request_id=request.request_id,
            )

        return LLMResponse(
            request_id=request.request_id,
            provider=self.name,
            model=self.model,
            content=content,
            finish_reason=finish_reason,
            latency_ms=latency_ms,
            usage=self._normalize_usage(getattr(response, "usage", None)),
            provider_request_id=getattr(response, "_request_id", None),
        )

    async def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:

        sdk = self._load_sdk()

        factory = self._client_factory if self._client_factory is not None else sdk.AsyncOpenAI

        generation = request.generation

        parameters: dict[str, Any] = {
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
            "temperature": generation.temperature,
            "max_completion_tokens": (generation.max_output_tokens),
            "stream": False,
            "store": False,
        }

        if generation.response_format == "json":
            parameters["response_format"] = {"type": "json_object"}

        start = time.perf_counter()

        try:
            async with asyncio.timeout(generation.timeout_seconds):
                async with factory(
                    api_key=self._api_key.get_secret_value(),
                    base_url="https://api.openai.com/v1",
                    timeout=generation.timeout_seconds,
                    max_retries=0,
                ) as client:
                    response = await client.chat.completions.create(**parameters)

            latency_ms = (time.perf_counter() - start) * 1000

            return self._normalize_response(
                response,
                request,
                latency_ms,
            )

        except ProviderError:
            raise

        except (
            TimeoutError,
            sdk.APIError,
            AttributeError,
            ValueError,
            TypeError,
        ) as error:
            raise self._normalize_error(
                error,
                sdk,
                request.request_id,
            ) from None
