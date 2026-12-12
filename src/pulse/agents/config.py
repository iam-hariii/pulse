"""Environment-driven configuration for Pulse LLM providers."""

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from pulse.agents.provider import (
    GenerationConfig,
    ProviderConfigurationError,
    ProviderName,
)


class LLMSettings(BaseSettings):
    """Validated runtime settings for the AI intelligence layer."""

    model_config = SettingsConfigDict(
        env_prefix="PULSE_LLM_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        frozen=True,
        str_strip_whitespace=True,
        allow_inf_nan=False,
    )

    provider: ProviderName = ProviderName.MOCK

    model: str | None = None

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

    max_retries: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    retry_base_delay_seconds: float = Field(
        default=1.0,
        gt=0,
        le=30.0,
    )

    max_concurrent_requests: int = Field(
        default=3,
        ge=1,
        le=50,
    )

    allow_external_requests: bool = False

    gemini_api_key: SecretStr | None = None

    openai_api_key: SecretStr | None = None

    anthropic_api_key: SecretStr | None = None

    ollama_base_url: str = "http://localhost:11434"

    @model_validator(mode="after")
    def validate_provider_configuration(self):
        if self.model is not None and not self.model.strip():
            raise ValueError("Model identifier cannot be empty")

        return self

    def get_model(self) -> str:
        """Resolve the configured provider model."""

        if self.model is not None:
            return self.model

        if self.provider == ProviderName.MOCK:
            return "pulse-mock-v1"

        raise ProviderConfigurationError(
            "An explicit model identifier is required",
            provider=self.provider,
        )

    def get_api_key(self) -> SecretStr | None:
        """Return the selected provider credential."""

        credentials = {
            ProviderName.GEMINI: self.gemini_api_key,
            ProviderName.OPENAI: self.openai_api_key,
            ProviderName.ANTHROPIC: self.anthropic_api_key,
        }

        return credentials.get(self.provider)

    def validate_runtime(self) -> None:
        """Validate configuration before provider initialization."""

        if self.provider == ProviderName.MOCK:
            return

        if not self.allow_external_requests:
            raise ProviderConfigurationError(
                "Non-mock provider requests are disabled",
                provider=self.provider,
            )

        self.get_model()

        if self.provider in (
            ProviderName.GEMINI,
            ProviderName.OPENAI,
            ProviderName.ANTHROPIC,
        ):
            api_key = self.get_api_key()

            if api_key is None or not api_key.get_secret_value().strip():
                raise ProviderConfigurationError(
                    "API key is required for the selected provider",
                    provider=self.provider,
                )

        if self.provider == ProviderName.OLLAMA and not self.ollama_base_url.startswith(
            ("http://", "https://")
        ):
            raise ProviderConfigurationError(
                "Invalid Ollama base URL",
                provider=self.provider,
            )

    def generation_config(self) -> GenerationConfig:
        """Build the normalized request generation configuration."""

        return GenerationConfig(
            temperature=self.temperature,
            max_output_tokens=self.max_output_tokens,
            timeout_seconds=self.timeout_seconds,
            response_format="json",
        )

    def safe_summary(self) -> dict[str, object]:
        """Return configuration metadata without exposing secrets."""

        api_key = self.get_api_key()

        return {
            "provider": self.provider.value,
            "model": (
                self.model or ("pulse-mock-v1" if self.provider == ProviderName.MOCK else None)
            ),
            "temperature": self.temperature,
            "max_output_tokens": self.max_output_tokens,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "retry_base_delay_seconds": (self.retry_base_delay_seconds),
            "max_concurrent_requests": (self.max_concurrent_requests),
            "allow_external_requests": (self.allow_external_requests),
            "api_key_configured": (
                api_key is not None and bool(api_key.get_secret_value().strip())
            ),
        }


def load_llm_settings() -> LLMSettings:
    """Load and validate the active provider configuration."""

    settings = LLMSettings()
    settings.validate_runtime()

    return settings
