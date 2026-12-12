"""Configuration-driven LLM provider creation for Pulse."""

from collections.abc import Callable, Mapping
from types import MappingProxyType

from pulse.agents.config import LLMSettings, load_llm_settings
from pulse.agents.provider import (
    LLMProvider,
    ProviderConfigurationError,
    ProviderName,
)
from pulse.agents.providers.anthropic import AnthropicLLMProvider
from pulse.agents.providers.gemini import GeminiLLMProvider
from pulse.agents.providers.mock import MockLLMProvider
from pulse.agents.providers.ollama import OllamaLLMProvider
from pulse.agents.providers.openai import OpenAILLMProvider

ProviderBuilder = Callable[[LLMSettings], LLMProvider]


def build_mock_provider(
    settings: LLMSettings,
) -> LLMProvider:
    """Initialize the deterministic offline provider."""

    return MockLLMProvider(
        model=settings.get_model(),
    )


def build_gemini_provider(
    settings: LLMSettings,
) -> LLMProvider:
    """Initialize the Google Gemini provider."""

    api_key = settings.get_api_key()

    if api_key is None:
        raise ProviderConfigurationError(
            "Gemini API key is required",
            provider=ProviderName.GEMINI,
        )

    return GeminiLLMProvider(
        model=settings.get_model(),
        api_key=api_key,
        allow_external_requests=(settings.allow_external_requests),
    )


def build_openai_provider(
    settings: LLMSettings,
) -> LLMProvider:
    """Initialize the OpenAI provider."""

    api_key = settings.get_api_key()

    if api_key is None:
        raise ProviderConfigurationError(
            "OpenAI API key is required",
            provider=ProviderName.OPENAI,
        )

    return OpenAILLMProvider(
        model=settings.get_model(),
        api_key=api_key,
        allow_external_requests=settings.allow_external_requests,
    )


def build_anthropic_provider(
    settings: LLMSettings,
) -> LLMProvider:
    """Build the Anthropic provider from validated settings."""

    api_key = settings.get_api_key()

    if api_key is None:
        raise ProviderConfigurationError(
            "Anthropic API key is required",
            provider=ProviderName.ANTHROPIC,
        )

    return AnthropicLLMProvider(
        model=settings.get_model(),
        api_key=api_key,
        allow_external_requests=(settings.allow_external_requests),
    )


def build_ollama_provider(
    settings: LLMSettings,
) -> LLMProvider:
    """Build the Ollama provider from validated settings."""

    return OllamaLLMProvider(
        model=settings.get_model(),
        base_url=settings.ollama_base_url,
        allow_external_requests=settings.allow_external_requests,
    )


DEFAULT_PROVIDER_BUILDERS: Mapping[ProviderName, ProviderBuilder] = MappingProxyType(
    {
        ProviderName.MOCK: build_mock_provider,
        ProviderName.GEMINI: build_gemini_provider,
        ProviderName.OPENAI: build_openai_provider,
        ProviderName.ANTHROPIC: build_anthropic_provider,
        ProviderName.OLLAMA: build_ollama_provider,
    }
)


class ProviderFactory:
    """Registry-based factory for interchangeable LLM providers."""

    def __init__(
        self,
        builders: Mapping[ProviderName, ProviderBuilder] | None = None,
    ) -> None:
        self._builders: dict[ProviderName, ProviderBuilder] = dict(DEFAULT_PROVIDER_BUILDERS)

        if builders is not None:
            for provider, builder in builders.items():
                self.register(provider, builder)

    @property
    def available_providers(
        self,
    ) -> tuple[ProviderName, ...]:
        """Return providers with registered implementations."""

        return tuple(
            sorted(
                self._builders,
                key=lambda provider: provider.value,
            )
        )

    def is_available(
        self,
        provider: ProviderName,
    ) -> bool:
        """Check whether a provider implementation is registered."""

        return provider in self._builders

    def register(
        self,
        provider: ProviderName,
        builder: ProviderBuilder,
        *,
        replace: bool = False,
    ) -> None:
        """Register a provider builder."""

        provider = ProviderName(provider)

        if not callable(builder):
            raise ProviderConfigurationError(
                "Provider builder must be callable",
                provider=provider,
            )

        if provider in self._builders and not replace:
            raise ProviderConfigurationError(
                "Provider implementation is already registered",
                provider=provider,
            )

        self._builders[provider] = builder

    def create(
        self,
        settings: LLMSettings | None = None,
    ) -> LLMProvider:
        """Create a provider from validated runtime configuration."""

        if settings is None:
            settings = load_llm_settings()

        settings.validate_runtime()

        provider_name = settings.provider

        builder = self._builders.get(provider_name)

        if builder is None:
            raise ProviderConfigurationError(
                f"Provider implementation is not registered: {provider_name.value}",
                provider=provider_name,
            )

        provider = builder(settings)

        if not isinstance(provider, LLMProvider):
            raise ProviderConfigurationError(
                "Provider builder returned an invalid implementation",
                provider=provider_name,
            )

        if provider.name != provider_name:
            raise ProviderConfigurationError(
                "Provider implementation identifier mismatch",
                provider=provider_name,
            )

        if provider.model != settings.get_model():
            raise ProviderConfigurationError(
                "Provider implementation model mismatch",
                provider=provider_name,
            )

        return provider


def create_provider(
    settings: LLMSettings | None = None,
) -> LLMProvider:
    """Create a provider using the default provider registry."""

    factory = ProviderFactory()

    return factory.create(settings)
