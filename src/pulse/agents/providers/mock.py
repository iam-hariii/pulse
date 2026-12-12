"""Deterministic offline LLM provider for development and testing."""

import hashlib
import json
from enum import StrEnum

from pulse.agents.provider import (
    FinishReason,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderAuthenticationError,
    ProviderName,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    TokenUsage,
)


class MockBehavior(StrEnum):
    """Supported mock provider execution scenarios."""

    SUCCESS = "success"
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    UNAVAILABLE = "unavailable"
    AUTHENTICATION_ERROR = "authentication_error"
    RESPONSE_ERROR = "response_error"
    MALFORMED_JSON = "malformed_json"
    CONTENT_FILTER = "content_filter"


class MockLLMProvider(LLMProvider):
    """Offline provider with deterministic, configurable behavior."""

    def __init__(
        self,
        model: str = "pulse-mock-v1",
        *,
        behavior: MockBehavior = MockBehavior.SUCCESS,
        response_content: str | None = None,
        latency_ms: float = 0.0,
    ) -> None:
        if not model.strip():
            raise ValueError("Mock model identifier cannot be empty")

        if response_content is not None and not response_content.strip():
            raise ValueError("Mock response content cannot be empty")

        if not 0.0 <= latency_ms < float("inf"):
            raise ValueError("Mock latency must be finite and non-negative")

        self._model = model.strip()
        self._behavior = MockBehavior(behavior)
        self._response_content = response_content
        self._latency_ms = latency_ms
        self._requests: list[LLMRequest] = []

    @property
    def name(self) -> ProviderName:
        """Return the normalized provider identifier."""

        return ProviderName.MOCK

    @property
    def model(self) -> str:
        """Return the configured mock model."""

        return self._model

    @property
    def behavior(self) -> MockBehavior:
        """Return the active simulation behavior."""

        return self._behavior

    @property
    def request_count(self) -> int:
        """Return the number of attempted requests."""

        return len(self._requests)

    @property
    def requests(self) -> tuple[LLMRequest, ...]:
        """Return an immutable snapshot of request history."""

        return tuple(self._requests)

    def reset_history(self) -> None:
        """Clear recorded request history."""

        self._requests.clear()

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Estimate tokens using a deterministic character heuristic."""

        if not text:
            return 0

        return (len(text) + 3) // 4

    def _request_fingerprint(
        self,
        request: LLMRequest,
    ) -> str:
        """Generate a stable fingerprint for the request."""

        serialized = request.model_dump_json()

        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _default_content(
        self,
        request: LLMRequest,
    ) -> str:
        """Generate an explicitly simulated response."""

        fingerprint = self._request_fingerprint(request)

        if request.generation.response_format == "text":
            return (
                "Simulated Pulse AI response. "
                "No external LLM was invoked. "
                f"Request ID: {request.request_id}. "
                "Human approval is required."
            )

        payload = {
            "request_id": request.request_id,
            "provider": self.name.value,
            "model": self.model,
            "status": "SIMULATED",
            "summary": (
                "Deterministic mock response generated for pipeline development and testing."
            ),
            "request_fingerprint": fingerprint,
            "execution_mode": "ADVISORY_ONLY",
            "requires_human_approval": True,
            "limitations": [
                "No external LLM was invoked.",
                "This response does not represent genuine AI reasoning.",
            ],
        }

        return json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def _simulate_failure(
        self,
        request: LLMRequest,
    ) -> None:
        """Raise a normalized provider exception when configured."""

        failures = {
            MockBehavior.TIMEOUT: (
                ProviderTimeoutError,
                "Simulated provider timeout",
            ),
            MockBehavior.RATE_LIMIT: (
                ProviderRateLimitError,
                "Simulated provider rate limit",
            ),
            MockBehavior.UNAVAILABLE: (
                ProviderUnavailableError,
                "Simulated provider unavailability",
            ),
            MockBehavior.AUTHENTICATION_ERROR: (
                ProviderAuthenticationError,
                "Simulated authentication failure",
            ),
            MockBehavior.RESPONSE_ERROR: (
                ProviderResponseError,
                "Simulated invalid provider response",
            ),
        }

        failure = failures.get(self._behavior)

        if failure is not None:
            exception_type, message = failure

            raise exception_type(
                message,
                provider=self.name,
                request_id=request.request_id,
            )

    async def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Return a deterministic response or simulated failure."""

        self._requests.append(request)

        self._simulate_failure(request)

        if self._latency_ms > request.generation.timeout_seconds * 1000:
            raise ProviderTimeoutError(
                "Simulated latency exceeded request timeout",
                provider=self.name,
                request_id=request.request_id,
            )

        finish_reason = FinishReason.STOP

        if self._behavior == MockBehavior.MALFORMED_JSON:
            content = '{"status": "SIMULATED", invalid_json'

        elif self._behavior == MockBehavior.CONTENT_FILTER:
            content = "Simulated content filter response."
            finish_reason = FinishReason.CONTENT_FILTER

        elif self._response_content is not None:
            content = self._response_content

        else:
            content = self._default_content(request)

        max_characters = request.generation.max_output_tokens * 4

        if len(content) > max_characters:
            content = content[:max_characters].rstrip()

            if not content:
                raise ProviderResponseError(
                    "Mock output is empty after truncation",
                    provider=self.name,
                    request_id=request.request_id,
                )

            if finish_reason != FinishReason.CONTENT_FILTER:
                finish_reason = FinishReason.LENGTH

        input_tokens = self.estimate_tokens(request.system_prompt) + self.estimate_tokens(
            request.user_prompt
        )

        output_tokens = self.estimate_tokens(content)

        usage = TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
        )

        fingerprint = self._request_fingerprint(request)

        return LLMResponse(
            request_id=request.request_id,
            provider=self.name,
            model=self.model,
            content=content,
            finish_reason=finish_reason,
            latency_ms=self._latency_ms,
            usage=usage,
            provider_request_id=f"mock-{fingerprint[:24]}",
        )
