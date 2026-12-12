"""Reliable asynchronous execution of Pulse LLM providers."""

import asyncio
from collections.abc import Callable

from pulse.agents.config import LLMSettings
from pulse.agents.provider import (
    GenerationConfig,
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
)
from pulse.agents.retry import (
    RetryPolicy,
    calculate_retry_delay,
    retry_fits_deadline,
    should_retry,
)
from pulse.agents.telemetry import (
    ExecutionErrorCategory,
    ExecutionStatus,
    ExecutionTelemetry,
    NoOpTelemetrySink,
    TelemetrySink,
)


class ReliableLLMProvider(LLMProvider):
    """Apply centralized reliability and telemetry policies."""

    def __init__(
        self,
        provider: LLMProvider,
        *,
        retry_policy: RetryPolicy | None = None,
        max_concurrent_requests: int = 3,
        random_source: Callable[[float, float], float] | None = None,
        telemetry_sink: TelemetrySink | None = None,
    ) -> None:
        if not isinstance(provider, LLMProvider):
            raise TypeError("Provider must implement the LLMProvider contract")

        if isinstance(provider, ReliableLLMProvider):
            raise ProviderConfigurationError(
                "Nested reliability wrappers are not permitted",
                provider=provider.name,
            )

        if (
            isinstance(max_concurrent_requests, bool)
            or not isinstance(max_concurrent_requests, int)
            or not 1 <= max_concurrent_requests <= 50
        ):
            raise ProviderConfigurationError(
                "Maximum concurrent requests must be between 1 and 50",
                provider=provider.name,
            )

        self._provider = provider

        self._retry_policy = retry_policy if retry_policy is not None else RetryPolicy()

        self._max_concurrent_requests = max_concurrent_requests
        self._random_source = random_source

        self._semaphore = asyncio.Semaphore(max_concurrent_requests)

        self._telemetry_sink = telemetry_sink if telemetry_sink is not None else NoOpTelemetrySink()

        self._telemetry_failures = 0

    @property
    def name(self) -> ProviderName:
        """Return the underlying provider identifier."""

        return self._provider.name

    @property
    def model(self) -> str:
        """Return the underlying model identifier."""

        return self._provider.model

    @property
    def retry_policy(self) -> RetryPolicy:
        """Return the active retry policy."""

        return self._retry_policy

    @property
    def max_concurrent_requests(self) -> int:
        """Return the configured concurrency limit."""

        return self._max_concurrent_requests

    @property
    def telemetry_sink(self) -> TelemetrySink:
        """Return the configured telemetry destination."""

        return self._telemetry_sink

    @property
    def telemetry_failures(self) -> int:
        """Return the number of telemetry recording failures."""

        return self._telemetry_failures

    @staticmethod
    def _classify_error(
        error: BaseException,
    ) -> ExecutionErrorCategory:
        """Classify failures without exposing exception content."""

        classifications = (
            (
                ProviderConfigurationError,
                ExecutionErrorCategory.CONFIGURATION,
            ),
            (
                ProviderAuthenticationError,
                ExecutionErrorCategory.AUTHENTICATION,
            ),
            (
                ProviderTimeoutError,
                ExecutionErrorCategory.TIMEOUT,
            ),
            (
                ProviderRateLimitError,
                ExecutionErrorCategory.RATE_LIMIT,
            ),
            (
                ProviderUnavailableError,
                ExecutionErrorCategory.UNAVAILABLE,
            ),
            (
                ProviderResponseError,
                ExecutionErrorCategory.INVALID_RESPONSE,
            ),
            (
                asyncio.CancelledError,
                ExecutionErrorCategory.CANCELLED,
            ),
        )

        for error_type, category in classifications:
            if isinstance(error, error_type):
                return category

        return ExecutionErrorCategory.INTERNAL

    @classmethod
    def from_settings(
        cls,
        provider: LLMProvider,
        settings: LLMSettings,
        *,
        telemetry_sink: TelemetrySink | None = None,
    ) -> "ReliableLLMProvider":
        """Construct a reliable provider using runtime settings."""

        settings.validate_runtime()

        if provider.name != settings.provider:
            raise ProviderConfigurationError(
                "Provider does not match runtime settings",
                provider=provider.name,
            )

        if provider.model != settings.get_model():
            raise ProviderConfigurationError(
                "Provider model does not match runtime settings",
                provider=provider.name,
            )

        return cls(
            provider,
            retry_policy=RetryPolicy.from_settings(settings),
            max_concurrent_requests=settings.max_concurrent_requests,
            telemetry_sink=telemetry_sink,
        )

    def _timeout_error(
        self,
        request: LLMRequest,
    ) -> ProviderTimeoutError:
        """Construct a sanitized execution timeout."""

        return ProviderTimeoutError(
            "LLM execution deadline exceeded",
            provider=self.name,
            request_id=request.request_id,
        )

    def _build_attempt_request(
        self,
        request: LLMRequest,
        remaining_seconds: float,
    ) -> LLMRequest:
        """Restrict an attempt to the remaining deadline."""

        if remaining_seconds <= 0:
            raise self._timeout_error(request)

        generation_data = request.generation.model_dump()

        generation_data["timeout_seconds"] = min(
            request.generation.timeout_seconds,
            remaining_seconds,
        )

        generation = GenerationConfig.model_validate(generation_data)

        return LLMRequest(
            request_id=request.request_id,
            system_prompt=request.system_prompt,
            user_prompt=request.user_prompt,
            generation=generation,
        )

    def _validate_response(
        self,
        response: LLMResponse,
        request: LLMRequest,
    ) -> LLMResponse:
        """Validate response identity before returning it."""

        metadata = {
            "provider": self.name,
            "request_id": request.request_id,
        }

        if not isinstance(response, LLMResponse):
            raise ProviderResponseError(
                "Provider returned an invalid response type",
                **metadata,
            )

        if response.request_id != request.request_id:
            raise ProviderResponseError(
                "Provider response request identifier mismatch",
                **metadata,
            )

        if response.provider != self.name:
            raise ProviderResponseError(
                "Provider response identifier mismatch",
                **metadata,
            )

        if response.model != self.model:
            raise ProviderResponseError(
                "Provider response model mismatch",
                **metadata,
            )

        return response

    async def generate(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """Execute and instrument one logical LLM request."""

        loop = asyncio.get_running_loop()

        started_at = loop.time()

        deadline = started_at + request.generation.timeout_seconds

        attempts_completed = 0

        queue_duration = 0.0
        provider_duration = 0.0
        retry_duration = 0.0

        final_response: LLMResponse | None = None

        status = ExecutionStatus.FAILED

        error_category: ExecutionErrorCategory | None = ExecutionErrorCategory.INTERNAL

        try:
            async with asyncio.timeout_at(deadline):
                while True:
                    try:
                        queue_started_at = loop.time()

                        try:
                            await self._semaphore.acquire()

                        finally:
                            queue_duration += loop.time() - queue_started_at

                        try:
                            remaining = deadline - loop.time()

                            attempt_request = self._build_attempt_request(
                                request,
                                remaining,
                            )

                            attempts_completed += 1

                            provider_started_at = loop.time()

                            try:
                                response = await self._provider.generate(attempt_request)

                            finally:
                                provider_duration += loop.time() - provider_started_at

                            final_response = self._validate_response(
                                response,
                                request,
                            )

                            status = ExecutionStatus.SUCCESS
                            error_category = None

                            return final_response

                        finally:
                            self._semaphore.release()

                    except ProviderError as error:
                        if attempts_completed == 0:
                            raise

                        if not should_retry(
                            error,
                            attempts_completed,
                            self._retry_policy,
                        ):
                            raise

                        delay = calculate_retry_delay(
                            attempts_completed,
                            self._retry_policy,
                            random_source=self._random_source,
                        )

                        remaining = deadline - loop.time()

                        if not retry_fits_deadline(
                            delay,
                            remaining,
                        ):
                            raise self._timeout_error(request) from None

                        retry_started_at = loop.time()

                        try:
                            await asyncio.sleep(delay)

                        finally:
                            retry_duration += loop.time() - retry_started_at

        except TimeoutError:
            status = ExecutionStatus.TIMEOUT
            error_category = ExecutionErrorCategory.TIMEOUT

            raise self._timeout_error(request) from None

        except ProviderTimeoutError:
            status = ExecutionStatus.TIMEOUT
            error_category = ExecutionErrorCategory.TIMEOUT

            raise

        except asyncio.CancelledError:
            status = ExecutionStatus.CANCELLED
            error_category = ExecutionErrorCategory.CANCELLED

            raise

        except Exception as error:
            status = ExecutionStatus.FAILED
            error_category = self._classify_error(error)

            raise

        finally:
            duration_ms = (loop.time() - started_at) * 1000

            try:
                event = ExecutionTelemetry(
                    request_id=request.request_id,
                    provider=self.name,
                    model=self.model,
                    status=status,
                    duration_ms=duration_ms,
                    queue_duration_ms=queue_duration * 1000,
                    provider_duration_ms=provider_duration * 1000,
                    retry_delay_ms=retry_duration * 1000,
                    attempt_count=attempts_completed,
                    retry_count=max(
                        attempts_completed - 1,
                        0,
                    ),
                    timeout_budget_ms=(request.generation.timeout_seconds * 1000),
                    finish_reason=(
                        final_response.finish_reason if final_response is not None else None
                    ),
                    usage=(final_response.usage if final_response is not None else None),
                    error_category=error_category,
                )

                self._telemetry_sink.emit(event)

            except Exception:  # noqa: BLE001
                # Telemetry failures must not alter the request outcome.
                self._telemetry_failures += 1
