"""Anthropic Claude LLM provider for Pulse."""

import asyncio
import time
from importlib import import_module

from pydantic import SecretStr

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


class AnthropicLLMProvider(LLMProvider):
    """Asynchronous Anthropic Messages API adapter."""

    def __init__(
        self,
        model: str,
        api_key: SecretStr | str,
        *,
        allow_external_requests: bool = False,
    ) -> None:

        if not allow_external_requests:
            raise ProviderConfigurationError(
                "External Anthropic requests are disabled",
                provider=ProviderName.ANTHROPIC,
            )

        if not model.strip():
            raise ProviderConfigurationError(
                "Anthropic model identifier cannot be empty",
                provider=ProviderName.ANTHROPIC,
            )

        secret = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)

        if not secret.get_secret_value().strip():
            raise ProviderConfigurationError(
                "Anthropic API key is required",
                provider=ProviderName.ANTHROPIC,
            )

        self._model = model.strip()
        self._api_key = secret

    @property
    def name(self) -> ProviderName:
        return ProviderName.ANTHROPIC

    @property
    def model(self) -> str:
        return self._model

    @staticmethod
    def _load_sdk():
        """Load the optional SDK only when needed."""

        try:
            return import_module("anthropic")

        except ImportError:
            raise ProviderConfigurationError(
                "Anthropic SDK is not installed. Install Pulse with the anthropic extra.",
                provider=ProviderName.ANTHROPIC,
            ) from None

    @staticmethod
    def _normalize_finish_reason(
        reason: str | None,
    ) -> FinishReason:

        mapping = {
            "end_turn": FinishReason.STOP,
            "stop_sequence": FinishReason.STOP,
            "max_tokens": FinishReason.LENGTH,
            "refusal": FinishReason.CONTENT_FILTER,
        }

        return mapping.get(
            reason,
            FinishReason.UNKNOWN,
        )

    @staticmethod
    def _normalize_usage(usage) -> TokenUsage | None:
        """Normalize input, cached input and output tokens."""

        if usage is None:
            return None

        input_tokens = getattr(
            usage,
            "input_tokens",
            None,
        )

        output_tokens = getattr(
            usage,
            "output_tokens",
            None,
        )

        if input_tokens is None or output_tokens is None:
            return None

        cache_creation_tokens = (
            getattr(
                usage,
                "cache_creation_input_tokens",
                0,
            )
            or 0
        )

        cache_read_tokens = (
            getattr(
                usage,
                "cache_read_input_tokens",
                0,
            )
            or 0
        )

        total_input = input_tokens + cache_creation_tokens + cache_read_tokens

        return TokenUsage(
            input_tokens=total_input,
            output_tokens=output_tokens,
            total_tokens=total_input + output_tokens,
        )

    def _normalize_response(
        self,
        response,
        request: LLMRequest,
        latency_ms: float,
    ) -> LLMResponse:

        finish_reason = self._normalize_finish_reason(response.stop_reason)

        text_blocks = [
            block.text
            for block in response.content
            if getattr(block, "type", None) == "text"
            and isinstance(
                getattr(block, "text", None),
                str,
            )
        ]

        content = "\n".join(text_blocks).strip()

        if not content:
            raise ProviderResponseError(
                "Anthropic returned no usable text content",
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
            usage=self._normalize_usage(response.usage),
            provider_request_id=getattr(
                response,
                "id",
                None,
            ),
        )

    def _normalize_error(
        self,
        error: Exception,
        request: LLMRequest,
        sdk,
    ) -> ProviderError:

        metadata = {
            "provider": self.name,
            "request_id": request.request_id,
        }

        if isinstance(
            error,
            (TimeoutError, sdk.APITimeoutError),
        ):
            return ProviderTimeoutError(
                "Anthropic request timed out",
                **metadata,
            )

        if isinstance(
            error,
            (
                sdk.AuthenticationError,
                sdk.PermissionDeniedError,
            ),
        ):
            return ProviderAuthenticationError(
                "Anthropic authentication or permission failed",
                **metadata,
            )

        if isinstance(error, sdk.RateLimitError):
            return ProviderRateLimitError(
                "Anthropic rate limit exceeded",
                **metadata,
            )

        if isinstance(
            error,
            (
                sdk.APIConnectionError,
                sdk.InternalServerError,
            ),
        ):
            return ProviderUnavailableError(
                "Anthropic service is unavailable",
                **metadata,
            )

        status_code = getattr(
            error,
            "status_code",
            None,
        )

        if status_code in (408, 504):
            return ProviderTimeoutError(
                "Anthropic request timed out",
                **metadata,
            )

        if isinstance(status_code, int) and status_code >= 500:
            return ProviderUnavailableError(
                "Anthropic service is unavailable",
                **metadata,
            )

        if isinstance(error, sdk.BadRequestError):
            return ProviderResponseError(
                "Anthropic rejected the request",
                **metadata,
            )

        return ProviderResponseError(
            "Anthropic returned an invalid response",
            **metadata,
        )

    async def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Generate a normalized asynchronous response."""

        sdk = self._load_sdk()

        generation = request.generation

        if generation.temperature > 1.0:
            raise ProviderConfigurationError(
                "Anthropic temperature must not exceed 1.0",
                provider=self.name,
                request_id=request.request_id,
            )

        system_prompt = request.system_prompt

        if generation.response_format == "json":
            system_prompt += (
                "\n\nReturn only a valid JSON object. "
                "Do not include Markdown code fences "
                "or explanatory text outside the JSON."
            )

        start = time.perf_counter()

        try:
            async with asyncio.timeout(generation.timeout_seconds):
                async with sdk.AsyncAnthropic(
                    api_key=self._api_key.get_secret_value(),
                    base_url="https://api.anthropic.com",
                    timeout=generation.timeout_seconds,
                    max_retries=0,
                ) as client:
                    response = await client.messages.create(
                        model=self.model,
                        system=system_prompt,
                        messages=[
                            {
                                "role": "user",
                                "content": request.user_prompt,
                            }
                        ],
                        temperature=generation.temperature,
                        max_tokens=generation.max_output_tokens,
                    )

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
                request,
                sdk,
            ) from None
