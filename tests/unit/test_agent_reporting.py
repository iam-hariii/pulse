"""Cross-report reconciliation tests for Pulse."""

import pytest
from pydantic import ValidationError

from pulse.agents.completeness import (
    ExpectedExecution,
    TelemetryCompletenessReport,
)
from pulse.agents.metrics import (
    OperationalMetricsReport,
    build_operational_metrics_report,
)
from pulse.agents.provider import (
    FinishReason,
    ProviderName,
    TokenUsage,
)
from pulse.agents.reporting import (
    CompletenessAwareReport,
    ReportTrustStatus,
    build_completeness_aware_report,
)
from pulse.agents.telemetry import (
    ExecutionErrorCategory,
    ExecutionStatus,
    ExecutionTelemetry,
)


def make_expected(
    request_id: str = "REQ-001",
) -> ExpectedExecution:
    return ExpectedExecution(
        request_id=request_id,
        provider=ProviderName.MOCK,
        model="pulse-mock-v1",
    )


def test_no_data_report():
    report = build_completeness_aware_report([], [])

    assert report.trust_status == ReportTrustStatus.UNAVAILABLE
    assert report.metrics_available is False
    assert report.is_trusted is False
    assert report.is_partial is False
    assert report.metrics_scope_requests is None
    assert report.completeness_pct is None
    assert report.operational_metrics is None


def test_all_telemetry_missing():
    report = build_completeness_aware_report(
        [make_expected()],
        [],
    )

    assert report.trust_status == ReportTrustStatus.PARTIAL
    assert report.metrics_available is True
    assert report.is_partial is True
    assert report.is_trusted is False
    assert report.metrics_scope_requests == 0
    assert report.completeness_pct == 0.0

    metrics = report.operational_metrics.global_metrics

    assert metrics.total_requests == 0
    assert metrics.reliability.success_rate_pct is None
    assert metrics.tokens.usage_coverage_pct is None
    assert metrics.retries.retry_rate_pct is None


def test_empty_operational_report():
    report = build_operational_metrics_report([])

    assert report.global_metrics.total_requests == 0
    assert report.provider_models == ()
    assert report.provider_count == 0
    assert report.provider_model_count == 0
    assert report.mock_request_count == 0
    assert report.non_mock_request_count == 0


def test_no_data_rejects_metrics():
    completeness = TelemetryCompletenessReport(
        expected_requests=0,
        observed_records=0,
        unique_observed_requests=0,
        matched_requests=0,
    )

    with pytest.raises(ValidationError):
        CompletenessAwareReport(
            completeness=completeness,
            operational_metrics=build_operational_metrics_report([]),
        )


def test_complete_report_requires_metrics():
    completeness = TelemetryCompletenessReport(
        expected_requests=1,
        observed_records=1,
        unique_observed_requests=1,
        matched_requests=1,
    )

    with pytest.raises(ValidationError):
        CompletenessAwareReport(
            completeness=completeness,
        )


def test_incomplete_report_requires_metrics():
    completeness = TelemetryCompletenessReport(
        expected_requests=1,
        observed_records=0,
        unique_observed_requests=0,
        matched_requests=0,
        missing_request_ids=("REQ-001",),
    )

    with pytest.raises(ValidationError):
        CompletenessAwareReport(
            completeness=completeness,
        )


def test_inconsistent_report_rejects_metrics():
    completeness = TelemetryCompletenessReport(
        expected_requests=1,
        observed_records=2,
        unique_observed_requests=1,
        matched_requests=0,
        duplicate_request_ids=("REQ-001",),
    )

    with pytest.raises(ValidationError):
        CompletenessAwareReport(
            completeness=completeness,
            operational_metrics=build_operational_metrics_report([]),
        )


def test_cross_report_count_mismatch():
    completeness = TelemetryCompletenessReport(
        expected_requests=1,
        observed_records=1,
        unique_observed_requests=1,
        matched_requests=1,
    )

    with pytest.raises(
        ValidationError,
        match="matched request counts do not reconcile",
    ):
        CompletenessAwareReport(
            completeness=completeness,
            operational_metrics=build_operational_metrics_report([]),
        )


def test_duplicate_expected_requests_rejected():
    expected = make_expected()

    with pytest.raises(
        ValueError,
        match="Duplicate expected request identifier",
    ):
        build_completeness_aware_report(
            [expected, expected],
            [],
        )


def test_invalid_expected_record_rejected():
    with pytest.raises(TypeError):
        build_completeness_aware_report(
            ["invalid"],
            [],
        )


def test_invalid_observed_record_rejected():
    with pytest.raises(TypeError):
        build_completeness_aware_report(
            [],
            ["invalid"],
        )


def test_generator_inputs():
    expected = (make_expected(f"REQ-{index:03d}") for index in range(3))

    observed = (item for item in ())

    report = build_completeness_aware_report(
        expected,
        observed,
    )

    assert report.completeness.expected_requests == 3
    assert report.completeness.missing_requests == 3
    assert report.metrics_scope_requests == 0
    assert report.trust_status == ReportTrustStatus.PARTIAL


def test_deterministic_missing_request_order():
    expected = [
        make_expected("REQ-003"),
        make_expected("REQ-001"),
        make_expected("REQ-002"),
    ]

    first = build_completeness_aware_report(
        expected,
        [],
    )

    second = build_completeness_aware_report(
        reversed(expected),
        [],
    )

    assert first.completeness.missing_request_ids == (
        "REQ-001",
        "REQ-002",
        "REQ-003",
    )

    assert first.model_dump_json() == second.model_dump_json()


@pytest.mark.parametrize("expected_count", [0, 1, 5])
def test_report_json_round_trip(expected_count):
    expected = [make_expected(f"REQ-{index:03d}") for index in range(expected_count)]

    report = build_completeness_aware_report(
        expected,
        [],
    )

    restored = CompletenessAwareReport.model_validate_json(
        report.model_dump_json(),
    )

    assert restored == report
    assert restored.trust_status == report.trust_status
    assert restored.metrics_scope_requests == report.metrics_scope_requests


def test_operational_report_json_round_trip():
    report = build_operational_metrics_report([])

    restored = OperationalMetricsReport.model_validate_json(
        report.model_dump_json(),
    )

    assert restored == report


def test_external_trust_status_rejected():
    report = build_completeness_aware_report([], [])

    payload = report.model_dump()
    payload["trust_status"] = "trusted"

    with pytest.raises(ValidationError):
        CompletenessAwareReport.model_validate(payload)


def test_unsupported_report_schema_rejected():
    report = build_completeness_aware_report([], [])

    payload = report.model_dump()
    payload["schema_version"] = "2.0"

    with pytest.raises(ValidationError):
        CompletenessAwareReport.model_validate(payload)


@pytest.fixture
def populated_telemetry():
    """Controlled offline multi-provider execution workload."""

    specifications = (
        (
            "REQ-001",
            ProviderName.MOCK,
            "pulse-mock-v1",
            ExecutionStatus.SUCCESS,
            100,
            1,
            None,
            (100, 50),
        ),
        (
            "REQ-002",
            ProviderName.MOCK,
            "pulse-mock-v1",
            ExecutionStatus.SUCCESS,
            200,
            1,
            None,
            (200, 100),
        ),
        (
            "REQ-003",
            ProviderName.GEMINI,
            "gemini-test-a",
            ExecutionStatus.SUCCESS,
            300,
            2,
            None,
            (300, 150),
        ),
        (
            "REQ-004",
            ProviderName.GEMINI,
            "gemini-test-a",
            ExecutionStatus.FAILED,
            400,
            2,
            ExecutionErrorCategory.UNAVAILABLE,
            None,
        ),
        (
            "REQ-005",
            ProviderName.OPENAI,
            "openai-test",
            ExecutionStatus.SUCCESS,
            500,
            1,
            None,
            (400, 200),
        ),
        (
            "REQ-006",
            ProviderName.OPENAI,
            "openai-test",
            ExecutionStatus.TIMEOUT,
            600,
            1,
            ExecutionErrorCategory.TIMEOUT,
            None,
        ),
        (
            "REQ-007",
            ProviderName.ANTHROPIC,
            "anthropic-test",
            ExecutionStatus.CANCELLED,
            50,
            0,
            ExecutionErrorCategory.CANCELLED,
            None,
        ),
        (
            "REQ-008",
            ProviderName.GEMINI,
            "gemini-test-b",
            ExecutionStatus.SUCCESS,
            250,
            1,
            None,
            None,
        ),
    )

    records = []

    for (
        request_id,
        provider,
        model,
        status,
        duration,
        attempts,
        error,
        tokens,
    ) in specifications:
        usage = None

        if tokens is not None:
            input_tokens, output_tokens = tokens

            usage = TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=input_tokens + output_tokens,
            )

        retry_delay = 50.0 if attempts > 1 else 0.0
        queue_duration = 20.0 if attempts == 0 else 10.0

        provider_duration = duration - queue_duration - retry_delay if attempts > 0 else 0.0

        records.append(
            ExecutionTelemetry(
                request_id=request_id,
                provider=provider,
                model=model,
                status=status,
                duration_ms=duration,
                queue_duration_ms=queue_duration,
                provider_duration_ms=provider_duration,
                retry_delay_ms=retry_delay,
                attempt_count=attempts,
                retry_count=max(attempts - 1, 0),
                timeout_budget_ms=550.0,
                finish_reason=(FinishReason.STOP if status == ExecutionStatus.SUCCESS else None),
                usage=usage,
                error_category=error,
            )
        )

    return tuple(records)


@pytest.fixture
def populated_expected(populated_telemetry):
    return tuple(
        ExpectedExecution(
            request_id=event.request_id,
            provider=event.provider,
            model=event.model,
        )
        for event in populated_telemetry
    )


@pytest.fixture
def populated_report(
    populated_expected,
    populated_telemetry,
):
    return build_completeness_aware_report(
        populated_expected,
        populated_telemetry,
    )


def test_populated_report_is_trusted(populated_report):
    assert populated_report.is_trusted
    assert not populated_report.is_partial
    assert populated_report.metrics_available
    assert populated_report.completeness_pct == 100.0
    assert populated_report.metrics_scope_requests == 8


def test_populated_reliability_metrics(populated_report):
    metrics = populated_report.operational_metrics
    reliability = metrics.global_metrics.reliability

    assert reliability.total_requests == 8
    assert reliability.successful_requests == 5
    assert reliability.failed_requests == 1
    assert reliability.timed_out_requests == 1
    assert reliability.cancelled_requests == 1
    assert reliability.deadline_exceeded_requests == 1

    assert reliability.success_rate_pct == 62.5
    assert reliability.failure_rate_pct == 12.5
    assert reliability.timeout_rate_pct == 12.5
    assert reliability.cancellation_rate_pct == 12.5
    assert reliability.deadline_violation_rate_pct == 12.5


def test_populated_latency_metrics(populated_report):
    metrics = populated_report.operational_metrics
    latency = metrics.global_metrics.latency.total

    assert latency.sample_count == 8
    assert latency.minimum_ms == 50.0
    assert latency.maximum_ms == 600.0
    assert latency.mean_ms == pytest.approx(300.0)
    assert latency.p50_ms == pytest.approx(275.0)
    assert latency.p95_ms == pytest.approx(565.0)
    assert latency.p99_ms == pytest.approx(593.0)


def test_populated_retry_metrics(populated_report):
    metrics = populated_report.operational_metrics
    retries = metrics.global_metrics.retries

    assert retries.total_requests == 8
    assert retries.attempted_requests == 7
    assert retries.unattempted_requests == 1
    assert retries.total_attempts == 9
    assert retries.total_retries == 2
    assert retries.retried_requests == 2
    assert retries.recovered_requests == 1
    assert retries.unrecovered_requests == 1
    assert retries.total_retry_delay_ms == 100.0

    assert retries.retry_rate_pct == 25.0
    assert retries.retry_recovery_rate_pct == 50.0
    assert retries.retry_non_recovery_rate_pct == 50.0
    assert retries.attempt_amplification == pytest.approx(9 / 7)
    assert retries.attempts_per_request == pytest.approx(9 / 8)
    assert retries.mean_retry_delay_per_request_ms == 12.5


def test_populated_token_metrics(populated_report):
    metrics = populated_report.operational_metrics
    tokens = metrics.global_metrics.tokens

    assert tokens.total_requests == 8
    assert tokens.successful_requests == 5
    assert tokens.unsuccessful_requests == 3

    assert tokens.requests_with_usage == 4
    assert tokens.requests_without_usage == 4
    assert tokens.successful_requests_without_usage == 1

    assert tokens.total_input_tokens == 1000
    assert tokens.total_output_tokens == 500
    assert tokens.total_tokens == 1500

    assert tokens.usage_coverage_pct == 50.0
    assert tokens.successful_usage_coverage_pct == 80.0
    assert tokens.missing_usage_rate_pct == 50.0

    assert tokens.mean_input_tokens == 250.0
    assert tokens.mean_output_tokens == 125.0
    assert tokens.mean_total_tokens == 375.0

    assert tokens.input_token_share_pct == pytest.approx(100 / 1.5)
    assert tokens.output_token_share_pct == pytest.approx(100 / 3)
    assert tokens.output_input_ratio == 0.5


def test_provider_model_group_counts(populated_report):
    metrics = populated_report.operational_metrics

    assert metrics.provider_count == 4
    assert metrics.provider_model_count == 5
    assert metrics.mock_request_count == 2
    assert metrics.non_mock_request_count == 6

    counts = {
        (group.provider, group.model): group.metrics.total_requests
        for group in metrics.provider_models
    }

    assert counts == {
        (ProviderName.ANTHROPIC, "anthropic-test"): 1,
        (ProviderName.GEMINI, "gemini-test-a"): 2,
        (ProviderName.GEMINI, "gemini-test-b"): 1,
        (ProviderName.MOCK, "pulse-mock-v1"): 2,
        (ProviderName.OPENAI, "openai-test"): 2,
    }


def test_provider_model_order(populated_report):
    groups = populated_report.operational_metrics.provider_models

    identities = [(group.provider.value, group.model) for group in groups]

    assert identities == sorted(identities)


def test_global_weighted_latency_reconciliation(populated_report):
    metrics = populated_report.operational_metrics

    for phase in ("total", "queue", "provider", "retry"):
        global_latency = getattr(
            metrics.global_metrics.latency,
            phase,
        )

        grouped_latency = [
            getattr(group.metrics.latency, phase) for group in metrics.provider_models
        ]

        weighted_mean = (
            sum(item.mean_ms * item.sample_count for item in grouped_latency)
            / global_latency.sample_count
        )

        assert global_latency.mean_ms == pytest.approx(weighted_mean)

        assert global_latency.minimum_ms == min(item.minimum_ms for item in grouped_latency)

        assert global_latency.maximum_ms == max(item.maximum_ms for item in grouped_latency)


def test_global_additive_metrics_reconciliation(populated_report):
    metrics = populated_report.operational_metrics

    for section in ("reliability", "retries", "tokens"):
        global_section = getattr(
            metrics.global_metrics,
            section,
        )

        for field_name in type(global_section).model_fields:
            global_value = getattr(
                global_section,
                field_name,
            )

            grouped_total = sum(
                getattr(
                    getattr(group.metrics, section),
                    field_name,
                )
                for group in metrics.provider_models
            )

            assert global_value == pytest.approx(grouped_total)


def test_global_percentiles_not_group_average(populated_report):
    metrics = populated_report.operational_metrics

    weighted_group_p95 = (
        sum(
            group.metrics.latency.total.p95_ms * group.metrics.total_requests
            for group in metrics.provider_models
        )
        / metrics.global_metrics.total_requests
    )

    global_p95 = metrics.global_metrics.latency.total.p95_ms

    assert global_p95 == pytest.approx(565.0)
    assert global_p95 != pytest.approx(weighted_group_p95)


def test_populated_partial_report(
    populated_expected,
    populated_telemetry,
):
    report = build_completeness_aware_report(
        populated_expected,
        populated_telemetry[:3],
    )

    assert report.is_partial
    assert not report.is_trusted
    assert report.completeness_pct == 37.5
    assert report.metrics_scope_requests == 3
    assert report.completeness.missing_requests == 5

    reliability = report.operational_metrics.global_metrics.reliability

    assert reliability.successful_requests == 3
    assert reliability.success_rate_pct == 100.0


def test_populated_duplicate_blocks_publication(
    populated_expected,
    populated_telemetry,
):
    report = build_completeness_aware_report(
        populated_expected,
        (*populated_telemetry, populated_telemetry[0]),
    )

    assert report.trust_status == ReportTrustStatus.UNTRUSTED
    assert report.completeness.duplicate_request_ids == ("REQ-001",)
    assert report.completeness.matched_requests == 7
    assert report.completeness_pct == 87.5
    assert report.operational_metrics is None


def test_populated_unexpected_blocks_publication(
    populated_expected,
    populated_telemetry,
):
    report = build_completeness_aware_report(
        populated_expected[:-1],
        populated_telemetry,
    )

    assert report.trust_status == ReportTrustStatus.UNTRUSTED
    assert report.completeness.unexpected_request_ids == ("REQ-008",)
    assert report.operational_metrics is None


def test_populated_identity_mismatch_blocks_publication(
    populated_expected,
    populated_telemetry,
):
    expected = list(populated_expected)

    expected[0] = ExpectedExecution(
        request_id="REQ-001",
        provider=ProviderName.MOCK,
        model="incorrect-model",
    )

    report = build_completeness_aware_report(
        expected,
        populated_telemetry,
    )

    assert report.trust_status == ReportTrustStatus.UNTRUSTED
    assert report.completeness.mismatched_requests == 1
    assert report.completeness.matched_requests == 7
    assert report.operational_metrics is None


def test_populated_json_round_trip(populated_report):
    restored = CompletenessAwareReport.model_validate_json(
        populated_report.model_dump_json(),
    )

    assert restored == populated_report
    assert restored.is_trusted
    assert restored.metrics_scope_requests == 8


def test_populated_generator_inputs(
    populated_expected,
    populated_telemetry,
    populated_report,
):
    report = build_completeness_aware_report(
        (item for item in populated_expected),
        (item for item in populated_telemetry),
    )

    assert report == populated_report


def test_populated_reverse_order_determinism(
    populated_expected,
    populated_telemetry,
    populated_report,
):
    report = build_completeness_aware_report(
        reversed(populated_expected),
        reversed(populated_telemetry),
    )

    assert report.model_dump_json() == populated_report.model_dump_json()


# ---------------------------------------------------------------------
# Adversarial operational report mutation tests
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value", "error"),
    [
        (
            "reliability.successful_requests",
            6,
            "Request outcome counts do not reconcile",
        ),
        (
            "reliability.deadline_exceeded_requests",
            9,
            "Deadline violations exceed total requests",
        ),
        (
            "retries.attempted_requests",
            6,
            "Attempted request counts do not reconcile",
        ),
        (
            "retries.total_attempts",
            10,
            "Provider attempt counts do not reconcile",
        ),
        (
            "retries.retried_requests",
            8,
            "Retried requests exceed attempted requests",
        ),
        (
            "retries.retried_requests",
            3,
            "Retried requests exceed total retries",
        ),
        (
            "retries.retried_requests",
            0,
            "Retries require at least one retried request",
        ),
        (
            "retries.recovered_requests",
            2,
            "Retry recovery counts do not reconcile",
        ),
        (
            "tokens.successful_requests",
            6,
            "Request outcome counts do not reconcile",
        ),
        (
            "tokens.requests_with_usage",
            5,
            "Usage availability counts do not reconcile",
        ),
        (
            "tokens.successful_requests_without_usage",
            2,
            "Successful request usage counts do not reconcile",
        ),
        (
            "tokens.total_tokens",
            1501,
            "Token consumption totals do not reconcile",
        ),
        (
            "latency.total.p95_ms",
            200.0,
            "Latency percentiles are not correctly ordered",
        ),
        (
            "latency.total.mean_ms",
            700.0,
            "Mean latency is outside the observed range",
        ),
        (
            "latency.total.p99_ms",
            None,
            "Non-empty latency metrics require all statistics",
        ),
        (
            "latency.queue.sample_count",
            7,
            "Execution latency sample counts do not reconcile",
        ),
        (
            "retries.total_retry_delay_ms",
            101.0,
            "Retry duration metrics do not reconcile",
        ),
    ],
)
def test_adversarial_global_metric_mutation(
    populated_report,
    path,
    value,
    error,
):
    """Reject corrupted individual metric fields."""

    payload = populated_report.model_dump(mode="json")

    target = payload["operational_metrics"]["global_metrics"]

    parts = path.split(".")

    for part in parts[:-1]:
        target = target[part]

    target[parts[-1]] = value

    with pytest.raises(ValidationError, match=error):
        CompletenessAwareReport.model_validate(payload)


@pytest.mark.parametrize(
    ("phase", "field", "value"),
    [
        ("total", "minimum_ms", 40.0),
        ("total", "maximum_ms", 610.0),
        ("total", "mean_ms", 301.0),
        ("queue", "minimum_ms", 9.0),
        ("queue", "maximum_ms", 21.0),
        ("queue", "mean_ms", 12.0),
        ("provider", "maximum_ms", 600.0),
        ("provider", "mean_ms", 270.0),
        ("retry", "maximum_ms", 51.0),
    ],
)
def test_adversarial_global_latency_reconciliation(
    populated_report,
    phase,
    field,
    value,
):
    """Reject plausible statistics that contradict grouped data."""

    payload = populated_report.model_dump(mode="json")

    latency = payload["operational_metrics"]["global_metrics"]["latency"]

    latency[phase][field] = value

    with pytest.raises(
        ValidationError,
        match=f"Global and grouped latency do not reconcile: {phase}",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_duplicate_provider_model(
    populated_report,
):
    """Reject duplicate provider-model identities."""

    payload = populated_report.model_dump(mode="json")

    groups = payload["operational_metrics"]["provider_models"]

    groups.append(groups[0].copy())

    with pytest.raises(
        ValidationError,
        match="Duplicate provider-model metrics identity",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_unsorted_provider_models(
    populated_report,
):
    """Reject noncanonical provider-model ordering."""

    payload = populated_report.model_dump(mode="json")

    groups = payload["operational_metrics"]["provider_models"]

    groups.reverse()

    with pytest.raises(
        ValidationError,
        match="Provider-model metrics must be deterministically ordered",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_missing_provider_model(
    populated_report,
):
    """Reject reports that silently omit a provider-model group."""

    payload = populated_report.model_dump(mode="json")

    payload["operational_metrics"]["provider_models"].pop()

    with pytest.raises(
        ValidationError,
        match="Global and grouped request counts do not reconcile",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_reconciled_token_inflation(
    populated_report,
):
    """Reject internally consistent but globally inflated token usage."""

    payload = populated_report.model_dump(mode="json")

    tokens = payload["operational_metrics"]["global_metrics"]["tokens"]

    tokens["total_input_tokens"] += 100
    tokens["total_tokens"] += 100

    with pytest.raises(
        ValidationError,
        match=r"Global and grouped metrics do not reconcile: tokens\.total_input_tokens",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_reconciled_outcome_mutation(
    populated_report,
):
    """Reject outcome changes that preserve local request totals."""

    payload = populated_report.model_dump(mode="json")

    reliability = payload["operational_metrics"]["global_metrics"]["reliability"]

    reliability["failed_requests"] -= 1
    reliability["timed_out_requests"] += 1

    with pytest.raises(
        ValidationError,
        match=r"Global and grouped metrics do not reconcile: reliability\.failed_requests",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_reconciled_retry_inflation(
    populated_report,
):
    """Reject inflated attempts despite valid local retry arithmetic."""

    payload = populated_report.model_dump(mode="json")

    retries = payload["operational_metrics"]["global_metrics"]["retries"]

    retries["total_attempts"] += 1
    retries["total_retries"] += 1

    with pytest.raises(
        ValidationError,
        match=r"Global and grouped metrics do not reconcile: retries\.total_attempts",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_cross_module_success_mismatch(
    populated_report,
):
    """Reject independently valid but contradictory outcome metrics."""

    payload = populated_report.model_dump(mode="json")

    reliability = payload["operational_metrics"]["global_metrics"]["reliability"]

    reliability["successful_requests"] -= 1
    reliability["failed_requests"] += 1

    with pytest.raises(
        ValidationError,
        match="Operational metrics success counts do not reconcile",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_unsupported_operational_schema(
    populated_report,
):
    """Reject unsupported nested operational report versions."""

    payload = populated_report.model_dump(mode="json")

    payload["operational_metrics"]["schema_version"] = "2.0"

    with pytest.raises(ValidationError):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_empty_provider_group(
    populated_report,
):
    """Reject provider-model groups without execution records."""

    payload = populated_report.model_dump(mode="json")

    empty_report = build_operational_metrics_report([])

    group = payload["operational_metrics"]["provider_models"][0]

    group["metrics"] = empty_report.global_metrics.model_dump(
        mode="json",
    )

    with pytest.raises(
        ValidationError,
        match="Provider-model groups cannot be empty",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_cross_module_request_count(
    populated_report,
):
    """Reject inconsistent request populations across metric sections."""

    payload = populated_report.model_dump(mode="json")

    retries = payload["operational_metrics"]["global_metrics"]["retries"]

    retries["total_requests"] += 1
    retries["unattempted_requests"] += 1

    with pytest.raises(
        ValidationError,
        match="Operational metrics request counts do not reconcile",
    ):
        CompletenessAwareReport.model_validate(payload)


def test_adversarial_completeness_count_inflation(
    populated_report,
):
    """Reject inflated matched execution counts."""

    payload = populated_report.model_dump(mode="json")

    payload["completeness"]["matched_requests"] += 1

    with pytest.raises(
        ValidationError,
        match="Matched requests exceed expected requests",
    ):
        CompletenessAwareReport.model_validate(payload)


# ---------------------------------------------------------------------
# Determinism and iterable safety
# ---------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(20))
def test_randomized_report_order_determinism(
    populated_expected,
    populated_telemetry,
    populated_report,
    seed,
):
    """Report output must not depend on telemetry arrival order."""

    import random

    rng = random.Random(seed)

    expected = list(populated_expected)
    observed = list(populated_telemetry)

    rng.shuffle(expected)
    rng.shuffle(observed)

    report = build_completeness_aware_report(
        expected,
        observed,
    )

    assert report == populated_report
    assert report.model_dump_json() == populated_report.model_dump_json()


@pytest.mark.parametrize(
    "container",
    [list, tuple, iter],
)
def test_report_iterable_equivalence(
    populated_expected,
    populated_telemetry,
    populated_report,
    container,
):
    """Equivalent iterable inputs must produce identical reports."""

    report = build_completeness_aware_report(
        container(populated_expected),
        container(populated_telemetry),
    )

    assert report == populated_report
    assert report.model_dump_json() == populated_report.model_dump_json()


class SingleUseIterable:
    """Reject accidental repeated traversal of input data."""

    def __init__(self, records):
        self._records = tuple(records)
        self.iteration_count = 0

    def __iter__(self):
        self.iteration_count += 1

        if self.iteration_count > 1:
            raise RuntimeError("Iterable consumed more than once")

        return iter(self._records)


def test_report_single_use_iterables(
    populated_expected,
    populated_telemetry,
    populated_report,
):
    """Consume each original input iterable exactly once."""

    expected = SingleUseIterable(populated_expected)
    observed = SingleUseIterable(populated_telemetry)

    report = build_completeness_aware_report(
        expected,
        observed,
    )

    assert expected.iteration_count == 1
    assert observed.iteration_count == 1
    assert report == populated_report


def test_operational_metrics_single_use_iterable(
    populated_telemetry,
    populated_report,
):
    """Prevent repeated consumption of operational metric inputs."""

    observed = SingleUseIterable(populated_telemetry)

    report = build_operational_metrics_report(observed)

    assert observed.iteration_count == 1
    assert report == populated_report.operational_metrics


def test_repeated_report_generation(
    populated_expected,
    populated_telemetry,
    populated_report,
):
    """Repeated execution must not accumulate hidden state."""

    expected_json = populated_report.model_dump_json()

    for _ in range(10):
        report = build_completeness_aware_report(
            populated_expected,
            populated_telemetry,
        )

        assert report.model_dump_json() == expected_json


def test_reporting_does_not_mutate_inputs(
    populated_expected,
    populated_telemetry,
):
    """Preserve input records and their original ordering."""

    expected = list(reversed(populated_expected))
    observed = list(reversed(populated_telemetry))

    expected_before = [record.model_dump_json() for record in expected]

    observed_before = [record.model_dump_json() for record in observed]

    build_completeness_aware_report(
        expected,
        observed,
    )

    assert [record.model_dump_json() for record in expected] == expected_before

    assert [record.model_dump_json() for record in observed] == observed_before


@pytest.mark.parametrize("seed", range(10))
def test_partial_report_order_determinism(
    populated_expected,
    populated_telemetry,
    seed,
):
    """Partial reports must also remain deterministic."""

    import random

    expected = list(populated_expected)
    observed = list(populated_telemetry[:3])

    baseline = build_completeness_aware_report(
        expected,
        observed,
    )

    rng = random.Random(seed)

    rng.shuffle(expected)
    rng.shuffle(observed)

    report = build_completeness_aware_report(
        expected,
        observed,
    )

    assert report.is_partial
    assert report.model_dump_json() == baseline.model_dump_json()


@pytest.mark.parametrize("seed", range(10))
def test_inconsistent_report_order_determinism(
    populated_expected,
    populated_telemetry,
    seed,
):
    """Corrupted telemetry must produce stable diagnostics."""

    import random

    expected = list(populated_expected[:-1])

    observed = [
        *populated_telemetry,
        populated_telemetry[0],
    ]

    baseline = build_completeness_aware_report(
        expected,
        observed,
    )

    rng = random.Random(seed)

    rng.shuffle(expected)
    rng.shuffle(observed)

    report = build_completeness_aware_report(
        expected,
        observed,
    )

    assert report.trust_status == ReportTrustStatus.UNTRUSTED
    assert report.operational_metrics is None
    assert report.model_dump_json() == baseline.model_dump_json()
