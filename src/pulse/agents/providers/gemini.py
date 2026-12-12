"""Google Gemini LLM provider adapter for Pulse."""

import asyncio
from time import perf_counter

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


class GeminiLLMProvider(LLMProvider):
    """Asynchronous Google Gemini provider implementation."""

    def __init__(
        self,
        model: str,
        api_key: SecretStr,
        *,
        allow_external_requests: bool = False,
    ) -> None:
        if not allow_external_requests:
            raise ProviderConfigurationError(
                "External Gemini requests are disabled",
                provider=ProviderName.GEMINI,
            )

        if not model.strip():
            raise ProviderConfigurationError(
                "Gemini model identifier cannot be empty",
                provider=ProviderName.GEMINI,
            )

        if not api_key.get_secret_value().strip():
            raise ProviderConfigurationError(
                "Gemini API key cannot be empty",
                provider=ProviderName.GEMINI,
            )

        try:
            import httpx
            from google import genai
            from google.genai import errors, types
        except ImportError:
            raise ProviderConfigurationError(
                "Gemini dependencies are missing. Install Pulse with the gemini extra.",
                provider=ProviderName.GEMINI,
            ) from None

        self._model = model.strip()
        self._api_key = api_key
        self._genai = genai
        self._types = types
        self._errors = errors
        self._httpx = httpx

    @property
    def name(self) -> ProviderName:
        """Return the normalized provider identifier."""

        return ProviderName.GEMINI

    @property
    def model(self) -> str:
        """Return the configured Gemini model."""

        return self._model

    @staticmethod
    def normalize_finish_reason(
        reason: str | None,
    ) -> FinishReason:
        """Translate Gemini completion reasons."""

        if reason == "STOP":
            return FinishReason.STOP

        if reason == "MAX_TOKENS":
            return FinishReason.LENGTH

        if reason in {
            "SAFETY",
            "RECITATION",
            "BLOCKLIST",
            "PROHIBITED_CONTENT",
            "SPII",
            "IMAGE_SAFETY",
            "IMAGE_PROHIBITED_CONTENT",
            "IMAGE_RECITATION",
        }:
            return FinishReason.CONTENT_FILTER

        return FinishReason.UNKNOWN

    @staticmethod
    def normalize_usage(
        metadata,
    ) -> TokenUsage | None:
        """Normalize Gemini token accounting metadata."""

        if metadata is None:
            return None

        input_tokens = metadata.prompt_token_count
        total_tokens = metadata.total_token_count

        if input_tokens is None or total_tokens is None:
            return None

        if input_tokens < 0 or total_tokens < input_tokens:
            return None

        # Includes all reported non-prompt tokens,
        # including reasoning tokens when applicable.
        output_tokens = total_tokens - input_tokens

        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )

    def normalize_api_error(
        self,
        error,
        request_id: str,
    ) -> ProviderError:
        """Translate SDK API errors into Pulse exceptions."""

        code = getattr(error, "code", None)

        context = {
            "provider": self.name,
            "request_id": request_id,
        }

        if code in {401, 403}:
            return ProviderAuthenticationError(
                "Gemini authentication or authorization failed",
                **context,
            )

        if code == 429:
            return ProviderRateLimitError(
                "Gemini API rate limit or quota exceeded",
                **context,
            )

        if code in {408, 504}:
            return ProviderTimeoutError(
                "Gemini API request timed out",
                **context,
            )

        if isinstance(code, int) and 500 <= code < 600:
            return ProviderUnavailableError(
                "Gemini API is temporarily unavailable",
                **context,
            )

        if code in {400, 404}:
            return ProviderConfigurationError(
                "Gemini rejected the request or model configuration",
                **context,
            )

        return ProviderResponseError(
            "Gemini API returned an unsuccessful response",
            **context,
        )

    def build_generation_config(
        self,
        request: LLMRequest,
    ):
        """Translate Pulse generation settings into Gemini settings."""

        mime_type = (
            "application/json" if request.generation.response_format == "json" else "text/plain"
        )

        return self._types.GenerateContentConfig(
            system_instruction=request.system_prompt,
            temperature=request.generation.temperature,
            max_output_tokens=request.generation.max_output_tokens,
            candidate_count=1,
            response_mime_type=mime_type,
        )

    def normalize_response(
        self,
        response,
        request: LLMRequest,
        latency_ms: float,
    ) -> LLMResponse:
        """Translate a Gemini response into the Pulse contract."""

        candidates = response.candidates or []

        if not candidates:
            raise ProviderResponseError(
                "Gemini returned no response candidates",
                provider=self.name,
                request_id=request.request_id,
            )

        candidate = candidates[0]

        raw_reason = candidate.finish_reason

        if raw_reason is not None:
            raw_reason = getattr(
                raw_reason,
                "value",
                raw_reason,
            )

        finish_reason = self.normalize_finish_reason(raw_reason)

        content = response.text

        if not content or not content.strip():
            raise ProviderResponseError(
                "Gemini returned empty response content",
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
            usage=self.normalize_usage(response.usage_metadata),
            provider_request_id=response.response_id,
        )

    async def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Execute an asynchronous Gemini generation request."""

        started = perf_counter()

        try:
            async with asyncio.timeout(request.generation.timeout_seconds):
                client = self._genai.Client(
                    vertexai=False,
                    api_key=self._api_key.get_secret_value(),
                    http_options=self._types.HttpOptions(
                        timeout=max(
                            1,
                            int(request.generation.timeout_seconds * 1000),
                        ),
                        retry_options=self._types.HttpRetryOptions(
                            attempts=1,
                        ),
                    ),
                )

                try:
                    response = await client.aio.models.generate_content(
                        model=self.model,
                        contents=request.user_prompt,
                        config=self.build_generation_config(request),
                    )
                finally:
                    try:
                        await client.aio.aclose()
                    finally:
                        client.close()

            latency_ms = (perf_counter() - started) * 1000

            return self.normalize_response(
                response,
                request,
                latency_ms,
            )

        except (
            TimeoutError,
            self._httpx.TimeoutException,
        ):
            raise ProviderTimeoutError(
                "Gemini generation exceeded request timeout",
                provider=self.name,
                request_id=request.request_id,
            ) from None

        except self._errors.APIError as error:
            raise self.normalize_api_error(
                error,
                request.request_id,
            ) from None

        except self._httpx.RequestError:
            raise ProviderUnavailableError(
                "Gemini API network request failed",
                provider=self.name,
                request_id=request.request_id,
            ) from None

        except ProviderError:
            raise

        except (ValueError, TypeError):
            raise ProviderResponseError(
                "Gemini returned invalid response data",
                provider=self.name,
                request_id=request.request_id,
            ) from None
