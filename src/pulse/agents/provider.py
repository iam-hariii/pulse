"""Provider-independent contracts for LLM integration."""

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProviderModel(BaseModel):
    """Common validation policy for provider contracts."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=True,
    )


class ProviderName(StrEnum):
    """Supported LLM provider identifiers."""

    MOCK = "mock"
    GEMINI = "gemini"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"


class FinishReason(StrEnum):
    """Normalized generation completion reasons."""

    STOP = "stop"
    LENGTH = "length"
    CONTENT_FILTER = "content_filter"
    UNKNOWN = "unknown"


class GenerationConfig(ProviderModel):
    """Provider-independent generation parameters."""

    temperature: float = Field(
        default=0.0,
        ge=0.0,
        le=2.0,
    )

    max_output_tokens: int = Field(
        default=2048,
        gt=0,
    )

    timeout_seconds: float = Field(
        default=30.0,
        gt=0,
        le=300.0,
    )

    response_format: Literal["text", "json"] = "json"


class LLMRequest(ProviderModel):
    """Validated request submitted to an LLM provider."""

    request_id: str = Field(min_length=1)

    system_prompt: str = Field(min_length=1)

    user_prompt: str = Field(min_length=1)

    generation: GenerationConfig = Field(
        default_factory=GenerationConfig,
    )


class TokenUsage(ProviderModel):
    """Normalized token consumption metadata."""

    input_tokens: int = Field(ge=0)

    output_tokens: int = Field(ge=0)

    total_tokens: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_total(self):
        expected_total = self.input_tokens + self.output_tokens

        if self.total_tokens != expected_total:
            raise ValueError("Token usage total does not reconcile")

        return self


class LLMResponse(ProviderModel):
    """Normalized response returned by an LLM provider."""

    request_id: str = Field(min_length=1)

    provider: ProviderName

    model: str = Field(min_length=1)

    content: str = Field(min_length=1)

    finish_reason: FinishReason = FinishReason.UNKNOWN

    latency_ms: float = Field(ge=0)

    usage: TokenUsage | None = None

    provider_request_id: str | None = None


class ProviderError(RuntimeError):
    """Base exception for normalized LLM provider failures."""

    retryable = False

    def __init__(
        self,
        message: str,
        *,
        provider: ProviderName,
        request_id: str | None = None,
    ):
        super().__init__(message)

        self.provider = provider
        self.request_id = request_id


class ProviderConfigurationError(ProviderError):
    """Provider configuration is missing or invalid."""


class ProviderAuthenticationError(ProviderError):
    """Provider authentication or authorization failed."""


class ProviderTimeoutError(ProviderError):
    """Provider exceeded the permitted response time."""

    retryable = True


class ProviderRateLimitError(ProviderError):
    """Provider rejected a request because of rate limits."""

    retryable = True


class ProviderUnavailableError(ProviderError):
    """Provider is temporarily unavailable."""

    retryable = True


class ProviderResponseError(ProviderError):
    """Provider returned an invalid or unusable response."""


class LLMProvider(ABC):
    """Abstract asynchronous interface for LLM providers."""

    @property
    @abstractmethod
    def name(self) -> ProviderName:
        """Return the normalized provider identifier."""
        raise NotImplementedError

    @property
    @abstractmethod
    def model(self) -> str:
        """Return the configured model identifier."""
        raise NotImplementedError

    @abstractmethod
    async def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Generate a normalized response for a validated request."""
        raise NotImplementedError
