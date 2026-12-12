"""Completeness-aware operational reporting for Pulse LLM execution."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Literal

from pydantic import model_validator

from pulse.agents.completeness import (
    ExpectedExecution,
    TelemetryCompletenessReport,
    TelemetryCompletenessStatus,
    reconcile_execution_telemetry,
)
from pulse.agents.metrics import (
    OperationalMetricsReport,
    build_operational_metrics_report,
)
from pulse.agents.provider import ProviderModel
from pulse.agents.telemetry import ExecutionTelemetry


class ReportTrustStatus(StrEnum):
    """Trust classification derived from telemetry reconciliation."""

    TRUSTED = "trusted"
    PARTIAL = "partial"
    UNTRUSTED = "untrusted"
    UNAVAILABLE = "unavailable"


class CompletenessAwareReport(ProviderModel):
    """Operational metrics accompanied by telemetry integrity evidence."""

    schema_version: Literal["1.0"] = "1.0"

    completeness: TelemetryCompletenessReport

    operational_metrics: OperationalMetricsReport | None = None

    @model_validator(mode="after")
    def validate_report(self):
        """Enforce completeness-aware metric publication."""

        status = self.completeness.status

        metrics_allowed = status in (
            TelemetryCompletenessStatus.COMPLETE,
            TelemetryCompletenessStatus.INCOMPLETE,
        )

        if metrics_allowed:
            if self.operational_metrics is None:
                raise ValueError("Reconciled telemetry requires an operational metrics report")

            total_requests = self.operational_metrics.global_metrics.total_requests

            if total_requests != self.completeness.matched_requests:
                raise ValueError("Operational metrics and matched request counts do not reconcile")

        elif self.operational_metrics is not None:
            raise ValueError(
                "Inconsistent or unavailable telemetry cannot publish operational metrics"
            )

        return self

    @property
    def trust_status(self) -> ReportTrustStatus:
        """Derive reporting trust from telemetry completeness."""

        mapping = {
            TelemetryCompletenessStatus.COMPLETE: ReportTrustStatus.TRUSTED,
            TelemetryCompletenessStatus.INCOMPLETE: ReportTrustStatus.PARTIAL,
            TelemetryCompletenessStatus.INCONSISTENT: ReportTrustStatus.UNTRUSTED,
            TelemetryCompletenessStatus.NO_DATA: ReportTrustStatus.UNAVAILABLE,
        }

        return mapping[self.completeness.status]

    @property
    def metrics_available(self) -> bool:
        """Indicate whether an operational metrics report is available."""

        return self.operational_metrics is not None

    @property
    def is_trusted(self) -> bool:
        """Indicate complete and consistent telemetry coverage."""

        return self.trust_status == ReportTrustStatus.TRUSTED

    @property
    def is_partial(self) -> bool:
        """Indicate that metrics describe only observed executions."""

        return self.trust_status == ReportTrustStatus.PARTIAL

    @property
    def metrics_scope_requests(self) -> int | None:
        """Return the number of requests represented by metrics."""

        if self.operational_metrics is None:
            return None

        return self.operational_metrics.global_metrics.total_requests

    @property
    def completeness_pct(self) -> float | None:
        """Expose reconciled telemetry completeness."""

        return self.completeness.completeness_pct


def build_completeness_aware_report(
    expected: Iterable[ExpectedExecution],
    observed: Iterable[ExecutionTelemetry],
) -> CompletenessAwareReport:
    """Build operational metrics from reconciled execution telemetry.

    Both reconciliation and aggregation operate on the same
    immutable input snapshots.

    Inconsistent telemetry is never passed to the operational
    metrics aggregation engine.

    Incomplete telemetry may produce partial metrics describing
    only the observed and unambiguously matched executions.
    """

    expected_records = tuple(expected)
    observed_records = tuple(observed)

    completeness = reconcile_execution_telemetry(
        expected=expected_records,
        observed=observed_records,
    )

    operational_metrics = None

    if completeness.status in (
        TelemetryCompletenessStatus.COMPLETE,
        TelemetryCompletenessStatus.INCOMPLETE,
    ):
        operational_metrics = build_operational_metrics_report(
            observed_records,
        )

    return CompletenessAwareReport(
        completeness=completeness,
        operational_metrics=operational_metrics,
    )
