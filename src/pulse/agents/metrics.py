"""Validated operational metrics for Pulse LLM execution."""

import math
from collections.abc import Iterable
from statistics import mean

from pydantic import Field, model_validator

from pulse.agents.provider import ProviderModel, ProviderName
from pulse.agents.telemetry import (
    ExecutionStatus,
    ExecutionTelemetry,
)


class LatencyMetrics(ProviderModel):
    """Descriptive statistics for execution durations."""

    sample_count: int = Field(ge=0)

    minimum_ms: float | None = Field(default=None, ge=0)
    maximum_ms: float | None = Field(default=None, ge=0)
    mean_ms: float | None = Field(default=None, ge=0)

    p50_ms: float | None = Field(default=None, ge=0)
    p95_ms: float | None = Field(default=None, ge=0)
    p99_ms: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_statistics(self):
        values = (
            self.minimum_ms,
            self.maximum_ms,
            self.mean_ms,
            self.p50_ms,
            self.p95_ms,
            self.p99_ms,
        )

        if self.sample_count == 0:
            if any(value is not None for value in values):
                raise ValueError("Empty latency metrics cannot contain statistics")

            return self

        if any(value is None for value in values):
            raise ValueError("Non-empty latency metrics require all statistics")

        if not (self.minimum_ms <= self.p50_ms <= self.p95_ms <= self.p99_ms <= self.maximum_ms):
            raise ValueError("Latency percentiles are not correctly ordered")

        if not self.minimum_ms <= self.mean_ms <= self.maximum_ms:
            raise ValueError("Mean latency is outside the observed range")

        return self


class ReliabilityMetrics(ProviderModel):
    """Reconciled logical request outcomes."""

    total_requests: int = Field(ge=0)

    successful_requests: int = Field(ge=0)
    failed_requests: int = Field(ge=0)
    timed_out_requests: int = Field(ge=0)
    cancelled_requests: int = Field(ge=0)

    deadline_exceeded_requests: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_counts(self):
        classified_requests = (
            self.successful_requests
            + self.failed_requests
            + self.timed_out_requests
            + self.cancelled_requests
        )

        if classified_requests != self.total_requests:
            raise ValueError("Request outcome counts do not reconcile")

        if self.deadline_exceeded_requests > self.total_requests:
            raise ValueError("Deadline violations exceed total requests")

        return self

    @property
    def success_rate_pct(self) -> float | None:
        return calculate_rate(
            self.successful_requests,
            self.total_requests,
        )

    @property
    def failure_rate_pct(self) -> float | None:
        return calculate_rate(
            self.failed_requests,
            self.total_requests,
        )

    @property
    def timeout_rate_pct(self) -> float | None:
        return calculate_rate(
            self.timed_out_requests,
            self.total_requests,
        )

    @property
    def cancellation_rate_pct(self) -> float | None:
        return calculate_rate(
            self.cancelled_requests,
            self.total_requests,
        )

    @property
    def deadline_violation_rate_pct(self) -> float | None:
        return calculate_rate(
            self.deadline_exceeded_requests,
            self.total_requests,
        )


def calculate_rate(
    numerator: int,
    denominator: int,
) -> float | None:
    """Calculate a bounded percentage without inventing data."""

    if (
        isinstance(numerator, bool)
        or isinstance(denominator, bool)
        or not isinstance(numerator, int)
        or not isinstance(denominator, int)
    ):
        raise TypeError("Rate counts must be integers")

    if numerator < 0 or denominator < 0:
        raise ValueError("Rate counts cannot be negative")

    if numerator > denominator:
        raise ValueError("Rate numerator exceeds denominator")

    if denominator == 0:
        return None

    return numerator / denominator * 100.0


class ExecutionLatencyMetrics(ProviderModel):
    """Latency statistics across logical execution phases."""

    total: LatencyMetrics
    queue: LatencyMetrics
    provider: LatencyMetrics
    retry: LatencyMetrics

    @model_validator(mode="after")
    def validate_sample_counts(self):
        counts = (
            self.total.sample_count,
            self.queue.sample_count,
            self.provider.sample_count,
            self.retry.sample_count,
        )

        if len(set(counts)) != 1:
            raise ValueError("Execution latency sample counts do not reconcile")

        return self


def _validate_duration(value: float) -> float:
    """Validate an individual duration measurement."""

    if isinstance(value, bool) or not isinstance(
        value,
        (int, float),
    ):
        raise TypeError("Duration must be numeric")

    duration = float(value)

    if not math.isfinite(duration):
        raise ValueError("Duration must be finite")

    if duration < 0:
        raise ValueError("Duration cannot be negative")

    return duration


def _linear_percentile(
    sorted_values: list[float],
    percentile: float,
) -> float:
    """Calculate a percentile using linear interpolation."""

    if not sorted_values:
        raise ValueError("Percentile calculation requires at least one value")

    if not math.isfinite(percentile) or not 0 <= percentile <= 100:
        raise ValueError("Percentile must be between 0 and 100")

    if len(sorted_values) == 1:
        return sorted_values[0]

    position = (len(sorted_values) - 1) * percentile / 100.0

    lower_index = math.floor(position)
    upper_index = math.ceil(position)

    if lower_index == upper_index:
        return sorted_values[lower_index]

    lower_value = sorted_values[lower_index]
    upper_value = sorted_values[upper_index]

    fraction = position - lower_index

    return lower_value + (upper_value - lower_value) * fraction


def summarize_latency(
    durations_ms: Iterable[float],
) -> LatencyMetrics:
    """Aggregate validated duration measurements."""

    values = sorted(_validate_duration(value) for value in durations_ms)

    if not values:
        return LatencyMetrics(sample_count=0)

    return LatencyMetrics(
        sample_count=len(values),
        minimum_ms=values[0],
        maximum_ms=values[-1],
        mean_ms=mean(values),
        p50_ms=_linear_percentile(values, 50),
        p95_ms=_linear_percentile(values, 95),
        p99_ms=_linear_percentile(values, 99),
    )


def aggregate_execution_latency(
    events: Iterable[ExecutionTelemetry],
) -> ExecutionLatencyMetrics:
    """Aggregate latency across all recorded execution phases."""

    records = tuple(events)

    if any(not isinstance(event, ExecutionTelemetry) for event in records):
        raise TypeError("Latency aggregation requires execution telemetry records")

    return ExecutionLatencyMetrics(
        total=summarize_latency(event.duration_ms for event in records),
        queue=summarize_latency(event.queue_duration_ms for event in records),
        provider=summarize_latency(event.provider_duration_ms for event in records),
        retry=summarize_latency(event.retry_delay_ms for event in records),
    )


class RetryMetrics(ProviderModel):
    """Reconciled retry activity across logical requests."""

    total_requests: int = Field(ge=0)
    attempted_requests: int = Field(ge=0)
    unattempted_requests: int = Field(ge=0)

    total_attempts: int = Field(ge=0)
    total_retries: int = Field(ge=0)

    retried_requests: int = Field(ge=0)
    recovered_requests: int = Field(ge=0)
    unrecovered_requests: int = Field(ge=0)

    total_retry_delay_ms: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_retry_counts(self):
        if self.attempted_requests + self.unattempted_requests != self.total_requests:
            raise ValueError("Attempted request counts do not reconcile")

        if self.attempted_requests + self.total_retries != self.total_attempts:
            raise ValueError("Provider attempt counts do not reconcile")

        if self.retried_requests > self.attempted_requests:
            raise ValueError("Retried requests exceed attempted requests")

        if self.retried_requests > self.total_retries:
            raise ValueError("Retried requests exceed total retries")

        if self.total_retries > 0 and self.retried_requests == 0:
            raise ValueError("Retries require at least one retried request")

        if self.recovered_requests + self.unrecovered_requests != self.retried_requests:
            raise ValueError("Retry recovery counts do not reconcile")

        if self.attempted_requests == 0 and self.total_retry_delay_ms > 0:
            raise ValueError("Retry delay requires an attempted request")

        return self

    @property
    def retry_rate_pct(self) -> float | None:
        """Percentage of logical requests requiring retries."""

        return calculate_rate(
            self.retried_requests,
            self.total_requests,
        )

    @property
    def retry_recovery_rate_pct(self) -> float | None:
        """Percentage of retried requests eventually succeeding."""

        return calculate_rate(
            self.recovered_requests,
            self.retried_requests,
        )

    @property
    def retry_non_recovery_rate_pct(self) -> float | None:
        """Percentage of retried requests not succeeding."""

        return calculate_rate(
            self.unrecovered_requests,
            self.retried_requests,
        )

    @property
    def attempt_amplification(self) -> float | None:
        """Provider attempts per attempted logical request."""

        if self.attempted_requests == 0:
            return None

        return self.total_attempts / self.attempted_requests

    @property
    def attempts_per_request(self) -> float | None:
        """Provider attempts per submitted logical request."""

        if self.total_requests == 0:
            return None

        return self.total_attempts / self.total_requests

    @property
    def mean_retry_delay_per_request_ms(self) -> float | None:
        """Average retry waiting time across logical requests."""

        if self.total_requests == 0:
            return None

        return self.total_retry_delay_ms / self.total_requests


def aggregate_reliability(
    events: Iterable[ExecutionTelemetry],
) -> ReliabilityMetrics:
    """Aggregate logical request outcomes and deadline compliance."""

    records = tuple(events)

    if any(not isinstance(event, ExecutionTelemetry) for event in records):
        raise TypeError("Reliability aggregation requires execution telemetry records")

    return ReliabilityMetrics(
        total_requests=len(records),
        successful_requests=sum(event.status == ExecutionStatus.SUCCESS for event in records),
        failed_requests=sum(event.status == ExecutionStatus.FAILED for event in records),
        timed_out_requests=sum(event.status == ExecutionStatus.TIMEOUT for event in records),
        cancelled_requests=sum(event.status == ExecutionStatus.CANCELLED for event in records),
        deadline_exceeded_requests=sum(event.deadline_exceeded for event in records),
    )


def aggregate_retries(
    events: Iterable[ExecutionTelemetry],
) -> RetryMetrics:
    """Aggregate provider workload and retry recovery behavior."""

    records = tuple(events)

    if any(not isinstance(event, ExecutionTelemetry) for event in records):
        raise TypeError("Retry aggregation requires execution telemetry records")

    attempted_requests = sum(event.attempt_count > 0 for event in records)

    retried_records = tuple(event for event in records if event.retry_count > 0)

    recovered_requests = sum(event.status == ExecutionStatus.SUCCESS for event in retried_records)

    return RetryMetrics(
        total_requests=len(records),
        attempted_requests=attempted_requests,
        unattempted_requests=(len(records) - attempted_requests),
        total_attempts=sum(event.attempt_count for event in records),
        total_retries=sum(event.retry_count for event in records),
        retried_requests=len(retried_records),
        recovered_requests=recovered_requests,
        unrecovered_requests=(len(retried_records) - recovered_requests),
        total_retry_delay_ms=math.fsum(event.retry_delay_ms for event in records),
    )


class TokenConsumptionMetrics(ProviderModel):
    """Observed final-response token consumption."""

    total_requests: int = Field(ge=0)

    successful_requests: int = Field(ge=0)
    unsuccessful_requests: int = Field(ge=0)

    requests_with_usage: int = Field(ge=0)
    requests_without_usage: int = Field(ge=0)

    successful_requests_without_usage: int = Field(ge=0)

    total_input_tokens: int = Field(ge=0)
    total_output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_token_accounting(self):
        if self.successful_requests + self.unsuccessful_requests != self.total_requests:
            raise ValueError("Request outcome counts do not reconcile")

        if self.requests_with_usage + self.requests_without_usage != self.total_requests:
            raise ValueError("Usage availability counts do not reconcile")

        if (
            self.requests_with_usage + self.successful_requests_without_usage
            != self.successful_requests
        ):
            raise ValueError("Successful request usage counts do not reconcile")

        if (
            self.successful_requests_without_usage + self.unsuccessful_requests
            != self.requests_without_usage
        ):
            raise ValueError("Missing usage counts do not reconcile")

        if self.total_input_tokens + self.total_output_tokens != self.total_tokens:
            raise ValueError("Token consumption totals do not reconcile")

        if self.requests_with_usage == 0 and self.total_tokens > 0:
            raise ValueError("Token consumption requires reported usage")

        return self

    @property
    def usage_coverage_pct(self) -> float | None:
        """Usage availability across all logical requests."""

        return calculate_rate(
            self.requests_with_usage,
            self.total_requests,
        )

    @property
    def successful_usage_coverage_pct(self) -> float | None:
        """Usage availability across successful requests."""

        return calculate_rate(
            self.requests_with_usage,
            self.successful_requests,
        )

    @property
    def missing_usage_rate_pct(self) -> float | None:
        """Percentage of requests without recorded usage."""

        return calculate_rate(
            self.requests_without_usage,
            self.total_requests,
        )

    @property
    def mean_input_tokens(self) -> float | None:
        """Average input tokens per usage-reporting request."""

        if self.requests_with_usage == 0:
            return None

        return self.total_input_tokens / self.requests_with_usage

    @property
    def mean_output_tokens(self) -> float | None:
        """Average output tokens per usage-reporting request."""

        if self.requests_with_usage == 0:
            return None

        return self.total_output_tokens / self.requests_with_usage

    @property
    def mean_total_tokens(self) -> float | None:
        """Average total tokens per usage-reporting request."""

        if self.requests_with_usage == 0:
            return None

        return self.total_tokens / self.requests_with_usage

    @property
    def input_token_share_pct(self) -> float | None:
        """Input share of observed token consumption."""

        return calculate_rate(
            self.total_input_tokens,
            self.total_tokens,
        )

    @property
    def output_token_share_pct(self) -> float | None:
        """Output share of observed token consumption."""

        return calculate_rate(
            self.total_output_tokens,
            self.total_tokens,
        )

    @property
    def output_input_ratio(self) -> float | None:
        """Observed output tokens per input token."""

        if self.total_input_tokens == 0:
            return None

        return self.total_output_tokens / self.total_input_tokens


def aggregate_token_consumption(
    events: Iterable[ExecutionTelemetry],
) -> TokenConsumptionMetrics:
    """Aggregate observed final-response token usage."""

    records = tuple(events)

    if any(not isinstance(event, ExecutionTelemetry) for event in records):
        raise TypeError("Token aggregation requires execution telemetry records")

    successful_requests = sum(event.status == ExecutionStatus.SUCCESS for event in records)

    usage_records = tuple(event.usage for event in records if event.usage is not None)

    requests_with_usage = len(usage_records)

    return TokenConsumptionMetrics(
        total_requests=len(records),
        successful_requests=successful_requests,
        unsuccessful_requests=(len(records) - successful_requests),
        requests_with_usage=requests_with_usage,
        requests_without_usage=(len(records) - requests_with_usage),
        successful_requests_without_usage=(successful_requests - requests_with_usage),
        total_input_tokens=sum(usage.input_tokens for usage in usage_records),
        total_output_tokens=sum(usage.output_tokens for usage in usage_records),
        total_tokens=sum(usage.total_tokens for usage in usage_records),
    )


def group_execution_telemetry(
    events: Iterable[ExecutionTelemetry],
) -> dict[
    tuple[ProviderName, str],
    tuple[ExecutionTelemetry, ...],
]:
    """Group telemetry by provider and model identity."""

    groups: dict[
        tuple[ProviderName, str],
        list[ExecutionTelemetry],
    ] = {}

    seen_request_ids: set[str] = set()

    for event in events:
        if not isinstance(event, ExecutionTelemetry):
            raise TypeError("Grouping requires execution telemetry records")

        if event.request_id in seen_request_ids:
            raise ValueError("Duplicate telemetry request identifier")

        seen_request_ids.add(event.request_id)

        key = (event.provider, event.model)

        groups.setdefault(key, []).append(event)

    return {
        key: tuple(groups[key])
        for key in sorted(
            groups,
            key=lambda item: (
                item[0].value,
                item[1],
            ),
        )
    }


class OperationalMetrics(ProviderModel):
    """Consolidated operational intelligence for logical requests."""

    latency: ExecutionLatencyMetrics
    reliability: ReliabilityMetrics
    retries: RetryMetrics
    tokens: TokenConsumptionMetrics

    @model_validator(mode="after")
    def validate_reconciliation(self):
        total_requests = self.reliability.total_requests

        counts = (
            self.latency.total.sample_count,
            self.latency.queue.sample_count,
            self.latency.provider.sample_count,
            self.latency.retry.sample_count,
            self.retries.total_requests,
            self.tokens.total_requests,
        )

        if any(count != total_requests for count in counts):
            raise ValueError("Operational metrics request counts do not reconcile")

        if self.tokens.successful_requests != self.reliability.successful_requests:
            raise ValueError("Operational metrics success counts do not reconcile")

        if self.retries.recovered_requests > self.reliability.successful_requests:
            raise ValueError("Recovered requests exceed successful requests")

        if self.retries.unrecovered_requests > self.tokens.unsuccessful_requests:
            raise ValueError("Unrecovered requests exceed unsuccessful requests")

        if total_requests > 0:
            expected_retry_delay = self.latency.retry.mean_ms * total_requests

            if not math.isclose(
                expected_retry_delay,
                self.retries.total_retry_delay_ms,
                rel_tol=1e-9,
                abs_tol=1e-6,
            ):
                raise ValueError("Retry duration metrics do not reconcile")

        return self

    @property
    def total_requests(self) -> int:
        """Number of recorded logical requests."""

        return self.reliability.total_requests


class ProviderModelMetrics(ProviderModel):
    """Operational intelligence for a provider-model identity."""

    provider: ProviderName
    model: str = Field(min_length=1)
    metrics: OperationalMetrics

    @model_validator(mode="after")
    def validate_group(self):
        if self.metrics.total_requests == 0:
            raise ValueError("Provider-model groups cannot be empty")

        return self

    @property
    def is_mock_provider(self) -> bool:
        """Identify mock-provider metrics."""

        return self.provider == ProviderName.MOCK


class OperationalMetricsReport(ProviderModel):
    """Reconciled global and provider-model operational metrics."""

    schema_version: str = Field(
        default="1.0",
        pattern=r"^1\.0$",
    )

    global_metrics: OperationalMetrics

    provider_models: tuple[ProviderModelMetrics, ...] = ()

    @model_validator(mode="after")
    def validate_report(self):
        identities = tuple((group.provider.value, group.model) for group in self.provider_models)

        if len(set(identities)) != len(identities):
            raise ValueError("Duplicate provider-model metrics identity")

        if identities != tuple(sorted(identities)):
            raise ValueError("Provider-model metrics must be deterministically ordered")

        grouped_requests = sum(group.metrics.total_requests for group in self.provider_models)

        if grouped_requests != self.global_metrics.total_requests:
            raise ValueError("Global and grouped request counts do not reconcile")

        # All stored fields in these schemas are additive counters
        # or additive durations.
        for section in ("reliability", "retries", "tokens"):
            global_section = getattr(
                self.global_metrics,
                section,
            )

            for field_name in type(global_section).model_fields:
                global_value = getattr(
                    global_section,
                    field_name,
                )

                grouped_values = [
                    getattr(
                        getattr(group.metrics, section),
                        field_name,
                    )
                    for group in self.provider_models
                ]

                if isinstance(global_value, float):
                    reconciled = math.isclose(
                        global_value,
                        math.fsum(grouped_values),
                        rel_tol=1e-9,
                        abs_tol=1e-6,
                    )
                else:
                    reconciled = global_value == sum(grouped_values)

                if not reconciled:
                    raise ValueError(
                        f"Global and grouped metrics do not reconcile: {section}.{field_name}"
                    )

        # Latency sample counts are additive, but percentiles are not.
        for phase in ("total", "queue", "provider", "retry"):
            global_latency = getattr(
                self.global_metrics.latency,
                phase,
            )

            grouped_latency = [
                getattr(group.metrics.latency, phase) for group in self.provider_models
            ]

            if global_latency.sample_count != sum(item.sample_count for item in grouped_latency):
                raise ValueError(f"Latency sample counts do not reconcile: {phase}")

            if not grouped_latency:
                continue

            expected_minimum = min(item.minimum_ms for item in grouped_latency)

            expected_maximum = max(item.maximum_ms for item in grouped_latency)

            expected_mean = math.fsum(
                item.mean_ms * (item.sample_count / global_latency.sample_count)
                for item in grouped_latency
            )

            comparisons = (
                (global_latency.minimum_ms, expected_minimum),
                (global_latency.maximum_ms, expected_maximum),
                (global_latency.mean_ms, expected_mean),
            )

            if any(
                not math.isclose(
                    actual,
                    expected,
                    rel_tol=1e-9,
                    abs_tol=1e-6,
                )
                for actual, expected in comparisons
            ):
                raise ValueError(f"Global and grouped latency do not reconcile: {phase}")

        return self

    @property
    def provider_count(self) -> int:
        """Number of distinct represented providers."""

        return len({group.provider for group in self.provider_models})

    @property
    def provider_model_count(self) -> int:
        """Number of distinct provider-model groups."""

        return len(self.provider_models)

    @property
    def mock_request_count(self) -> int:
        """Number of requests attributed to the mock provider."""

        return sum(
            group.metrics.total_requests for group in self.provider_models if group.is_mock_provider
        )

    @property
    def non_mock_request_count(self) -> int:
        """Number of requests attributed to non-mock providers."""

        return self.global_metrics.total_requests - self.mock_request_count


def _aggregate_operational_metrics(
    records: tuple[ExecutionTelemetry, ...],
) -> OperationalMetrics:
    """Combine existing aggregation engines."""

    return OperationalMetrics(
        latency=aggregate_execution_latency(records),
        reliability=aggregate_reliability(records),
        retries=aggregate_retries(records),
        tokens=aggregate_token_consumption(records),
    )


def build_operational_metrics_report(
    events: Iterable[ExecutionTelemetry],
) -> OperationalMetricsReport:
    """Build a validated operational report from execution telemetry."""

    records = tuple(events)

    # Validate types and globally unique request identifiers.
    groups = group_execution_telemetry(records)

    global_metrics = _aggregate_operational_metrics(records)

    provider_models = tuple(
        ProviderModelMetrics(
            provider=provider,
            model=model,
            metrics=_aggregate_operational_metrics(group_records),
        )
        for (provider, model), group_records in groups.items()
    )

    return OperationalMetricsReport(
        global_metrics=global_metrics,
        provider_models=provider_models,
    )
